"""
CURL command parsing and execution functionality.
"""
import json
import re
from typing import List, Dict, Any, Optional
import requests
from urllib.parse import urlparse

from config.settings import CONFIG
from src.logger import logger

class CurlHandler:
    """Handle CURL commands parsing and execution."""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the CURL handler.
        
        Args:
            config: Optional configuration override
        """
        self.config = config or CONFIG
        # Import URLHandler here to avoid circular imports
        from src.url_handler import URLHandler
        self.url_handler = URLHandler(config)
        logger.debug("CURL handler initialized")
    
    def parse_curl_command(self, curl_command: str) -> Dict[str, Any]:
        """
        Parse a CURL command into its components.
        
        Args:
            curl_command: CURL command string
            
        Returns:
            Dictionary with parsed components (url, headers, method, data)
        """
        # Clean up the curl command - handle multiline commands
        curl_command = curl_command.strip()
        # Remove line continuation characters and newlines
        curl_command = re.sub(r'\s*\\\s*\n\s*', ' ', curl_command)
        curl_command = re.sub(r'\s+', ' ', curl_command)
        
        logger.debug(f"Cleaned curl command: {curl_command[:200]}...")
        
        # Extract URL - try multiple patterns
        url = None
        url_patterns = [
            r"curl\s+['\"](https?://[^'\"]+)['\"]",  # quoted URL
            r"curl\s+(https?://[^\s]+)",              # unquoted URL
        ]
        
        for pattern in url_patterns:
            url_match = re.search(pattern, curl_command)
            if url_match:
                url = url_match.group(1)
                break
        
        if not url:
            logger.error(f"No URL found in curl command: {curl_command[:100]}...")
            raise ValueError("No URL found in curl command")
            
        # Unescape shell-escaped characters in URL
        url = url.replace('\\[', '[').replace('\\]', ']').replace('\\&', '&')
            
        logger.debug(f"Extracted URL: {url}")
        
        # Extract headers
        headers = {}
        header_patterns = [
            r"-H\s+['\"]([^'\"]*?)['\"]",  # -H 'header: value'
            r"-H\s+([^\s-][^-]*?)(?=\s+-|$)",  # -H header without quotes
        ]
        
        for pattern in header_patterns:
            header_matches = re.finditer(pattern, curl_command)
            for match in header_matches:
                header_line = match.group(1).strip()
                if ':' in header_line:
                    key, value = header_line.split(':', 1)
                    headers[key.strip()] = value.strip()
        
        logger.debug(f"Extracted {len(headers)} headers")
        
        # Extract cookies (using -b flag)
        cookie_patterns = [
            r"-b\s+['\"]([^'\"]*)['\"]",  # -b 'cookie=value'
            r"--cookie\s+['\"]([^'\"]*)['\"]",  # --cookie 'cookie=value'
        ]
        
        cookies = []
        for pattern in cookie_patterns:
            cookie_matches = re.finditer(pattern, curl_command)
            for match in cookie_matches:
                cookie_data = match.group(1).strip()
                cookies.append(cookie_data)
        
        # Convert cookies to Cookie header
        if cookies:
            cookie_header = '; '.join(cookies)
            headers['Cookie'] = cookie_header
            logger.debug(f"Extracted cookies and added Cookie header: {len(cookie_header)} chars")
        
        logger.debug(f"Final headers count: {len(headers)}")
        
        # Determine HTTP method
        method = 'GET'  # Default
        if '-X' in curl_command:
            method_match = re.search(r"-X\s+['\"]?(.*?)['\"]?(?=\s|$)", curl_command)
            if method_match:
                method = method_match.group(1).upper()
        elif '--data' in curl_command or '-d' in curl_command:
            method = 'POST'  # Assume POST if data is provided
        
        logger.debug(f"Determined method: {method}")
        
        # Extract data
        data = None
        data_patterns = [
            r"--data(?:-raw)?\s+'([^']*)'",  # --data-raw 'data' - single quotes
            r'--data(?:-raw)?\s+"([^"]*)"',  # --data-raw "data" - double quotes  
            r"--data(?:-raw)?\s+([^\s-][^-]*?)(?=\s+-|$)",  # --data without quotes
        ]
        
        for pattern in data_patterns:
            data_match = re.search(pattern, curl_command, re.DOTALL)
            if data_match:
                data = data_match.group(1)
                break
        
        if data:
            logger.debug(f"Extracted data: {data[:100]}...")
        
        return {
            'url': url,
            'headers': headers,
            'method': method,
            'data': data
        }
    
    def execute_curl(self, curl_command: str) -> requests.Response:
        """
        Execute a CURL command and return the response.
        
        Args:
            curl_command: CURL command string
            
        Returns:
            Requests response object
        """
        parsed = self.parse_curl_command(curl_command)
        
        logger.info(f"Executing curl request to {parsed['url']}")
        logger.debug(f"Method: {parsed['method']}, Headers: {parsed['headers']}")
        
        response = requests.request(
            method=parsed['method'],
            url=parsed['url'],
            headers=parsed['headers'],
            data=parsed['data'],
            verify=False  # Disable SSL verification as in original code
        )
        
        logger.info(f"Request completed with status code: {response.status_code}")
        return response
    
    def extract_urls_from_curl(self, curl_command: str) -> List[str]:
        """
        Execute a curl command and extract URLs from the response.
        
        Args:
            curl_command: CURL command string
            
        Returns:
            List of extracted image URLs
        """
        try:
            # Execute the curl command
            response = self.execute_curl(curl_command)
            
            # Log response details
            logger.debug(f"Response content type: {response.headers.get('Content-Type', 'unknown')}")
            logger.debug(f"Response text length: {len(response.text)}")
            logger.debug(f"Response text preview: {response.text[:500]}...")
            
            # Check if response is JSON
            content_type = response.headers.get('Content-Type', '')
            if 'application/json' in content_type or response.text.strip().startswith('{'):
                try:
                    json_data = response.json()
                    logger.debug(f"Successfully parsed JSON response")
                    
                    # Check for API errors
                    if isinstance(json_data, dict):
                        status = json_data.get('status', True)
                        if not status:
                            error_msg = json_data.get('message', 'Unknown error')
                            logger.warning(f"API returned error: {error_msg}")
                            logger.warning("This might be due to authentication issues - check if cookies/session are valid")
                            # Still try to extract URLs in case there are any
                        
                        # Log API response structure
                        if 'response' in json_data:
                            response_data = json_data['response']
                            if isinstance(response_data, dict) and 'ready' in response_data:
                                ready_items = response_data['ready']
                                if isinstance(ready_items, list):
                                    logger.info(f"API returned {len(ready_items)} ready items")
                                else:
                                    logger.info(f"API response.ready is not a list: {type(ready_items)}")
                            else:
                                logger.info(f"API response structure: {list(response_data.keys()) if isinstance(response_data, dict) else type(response_data)}")
                    
                    # Use URLHandler for URL extraction from JSON
                    urls = self.url_handler._extract_urls_from_json(json_data)
                    logger.info(f"Extracted {len(urls)} URLs from JSON response")
                    if urls:
                        logger.debug(f"Sample extracted URLs: {urls[:3]}")
                    else:
                        logger.warning("No URLs extracted from response - check API response and authentication")
                    return urls
                except json.JSONDecodeError as e:
                    logger.warning(f"Failed to decode JSON response: {e}, falling back to text extraction")
            
            # Extract URLs from text using URLHandler
            logger.debug("Extracting URLs from text response")
            urls = self.url_handler._extract_urls_from_text(response.text)
            logger.info(f"Extracted {len(urls)} URLs from text response")
            return urls
            
        except Exception as e:
            logger.error(f"Error executing curl command: {e}")
            return []
    
    def extract_urls_from_curl_file(self, file_path: str) -> List[str]:
        """
        Extract URLs from a file containing one or more curl commands.
        
        Args:
            file_path: Path to file with curl commands
            
        Returns:
            List of extracted URLs
        """
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            logger.debug(f"Read curl file content: {len(content)} characters")
            logger.debug(f"File content preview: {content[:200]}...")
            
            # Try to extract the full curl command including multiline commands
            # Look for curl commands that might span multiple lines
            curl_patterns = [
                # Pattern for complete multiline curl commands with line continuations
                re.compile(r'curl\s+.*?(?=\n\s*(?:curl\s+|$))', re.MULTILINE | re.DOTALL),
                # Pattern for single curl command (entire file)
                re.compile(r'curl\s+.*', re.MULTILINE | re.DOTALL)
            ]
            
            curl_commands = []
            for i, pattern in enumerate(curl_patterns):
                matches = pattern.findall(content)
                curl_commands.extend(matches)
                if matches:
                    logger.debug(f"Pattern {i+1} found {len(matches)} curl commands")
                    logger.debug(f"First command length: {len(matches[0])} chars")
                    break
            
            # If no curl commands found, assume the entire content is one curl command
            if not curl_commands:
                logger.info("No curl commands found with patterns, treating entire file as single curl command")
                curl_commands = [content.strip()]
            
            logger.info(f"Found {len(curl_commands)} curl commands to process")
            
            # Extract URLs from each curl command
            all_urls = []
            for i, cmd in enumerate(curl_commands):
                logger.debug(f"Processing curl command {i+1}/{len(curl_commands)}")
                cmd = cmd.strip()
                if cmd:
                    urls = self.extract_urls_from_curl(cmd)
                    all_urls.extend(urls)
                    logger.debug(f"Command {i+1} extracted {len(urls)} URLs")
            
            logger.info(f"Total extracted URLs from file: {len(all_urls)}")
            return all_urls
            
        except Exception as e:
            logger.error(f"Error processing curl file {file_path}: {e}")
            return []