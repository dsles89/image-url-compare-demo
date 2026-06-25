"""
URL handling and transformation functionality.
"""
import re
import json
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from urllib.parse import urlparse, urljoin
import logging
import requests
from requests.exceptions import RequestException

from config.settings import CONFIG
from src.logger import logger

class URLHandler:
    """Handles URL processing and transformation."""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the URL handler.
        
        Args:
            config: Optional configuration override
        """
        self.config = config or CONFIG
        self.request_config = self.config['request']
        
        # Get original URL settings
        self.request_cloud_urls = self.request_config.get('request_cloud_urls', True)
        self.original_cloud_domain = self.request_config.get('original_cloud_domain', 'origin.demo-cdn.local')
        
        # Get comparison settings
        self.comparison_config = self.request_config.get('comparison', {})
        self.comparison_host = self.comparison_config.get('host', 'processor.demo-cdn.local')
        self.comparison_headers = self.comparison_config.get('headers', {})
        self.blocked_domains = self.request_config.get('blocked_domains', [])
        self.trusted_image_domains = self.request_config.get('trusted_image_domains', [])
        
        # Compile regex patterns for image extensions and URL extraction
        self.image_extensions = re.compile(r'\.(jpg|jpeg|png|gif|webp|avif|tiff?|bmp)$', re.I)
        self.url_pattern = re.compile(r'https?://[^\s<>"]+|www\.[^\s<>"]+')
        
        # Session for URL validation
        self.session = requests.Session()
        self.session.verify = False  # Disable SSL verification for development
        
        logger.debug(f"URL handler initialized:")
        logger.debug(f"  Original URLs: transform={self.request_cloud_urls}, domain={self.original_cloud_domain}")
        logger.debug(f"  Comparison URLs: host={self.comparison_host}, headers={self.comparison_headers}")
    
    def _validate_url_availability(self, url: str) -> Tuple[bool, Optional[str]]:
        """
        Validate if URL is accessible, trying both HTTPS and HTTP if needed.
        
        Args:
            url: URL to validate
            
        Returns:
            Tuple of (is_valid, working_url)
        """
        parsed = urlparse(url)
        if not parsed.scheme:
            # Try HTTPS first
            https_url = f"https://{url}"
            try:
                response = self.session.head(https_url, timeout=5, allow_redirects=True)
                if response.ok:
                    return True, https_url
            except RequestException:
                pass
            
            # Try HTTP if HTTPS fails
            http_url = f"http://{url}"
            try:
                response = self.session.head(http_url, timeout=5, allow_redirects=True)
                if response.ok:
                    return True, http_url
            except RequestException:
                pass
            
            return False, None
        
        # URL already has scheme, try as is
        try:
            response = self.session.head(url, timeout=5, allow_redirects=True)
            if response.ok:
                return True, url
        except RequestException:
            # If HTTPS fails, try HTTP
            if parsed.scheme == 'https':
                http_url = f"http://{parsed.netloc}{parsed.path}{parsed.query}"
                try:
                    response = self.session.head(http_url, timeout=5, allow_redirects=True)
                    if response.ok:
                        return True, http_url
                except RequestException:
                    pass
        
        return False, None
    
    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL format and validate availability.
        
        Args:
            url: URL to normalize
            
        Returns:
            Normalized URL
        """
        # Remove any whitespace
        url = url.strip()
        
        # Parse URL to check if it already has a scheme
        parsed = urlparse(url)
        if parsed.scheme:
            # URL already has a scheme, validate as is
            is_valid, working_url = self._validate_url_availability(url)
            if is_valid:
                return working_url
        else:
            # No scheme, try with https://
            https_url = f"https://{url}"
            is_valid, working_url = self._validate_url_availability(https_url)
            if is_valid:
                return working_url
            
            # Try with http:// if https fails
            http_url = f"http://{url}"
            is_valid, working_url = self._validate_url_availability(http_url)
            if is_valid:
                return working_url
        
        # If all attempts fail, return original URL with https://
        logger.warning(f"Could not validate URL availability: {url}")
        return url if parsed.scheme else f"https://{url}"
    
    def _is_valid_image_url(self, url: str) -> bool:
        """
        Check if URL appears to be an image. 
        
        Args:
            url: URL to check
            
        Returns:
            True if URL appears to be an image
        """
        try:
            parsed = urlparse(url)
            path = parsed.path.lower()
            netloc = parsed.netloc.lower()
            
            for blocked in self.blocked_domains:
                if blocked and blocked in netloc:
                    return False

            # Check for obvious non-image extensions first
            non_image_extensions = ['.pdf', '.doc', '.docx', '.txt', '.html', '.php', '.asp', '.jsp', '.xml']
            if any(ext in path for ext in non_image_extensions):
                return False
            
            # Check for obvious image extensions
            if self.image_extensions.search(url):
                return True
                
            # Check for image patterns in path
            if any(ext in path for ext in ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.avif', '.tiff', '.bmp']):
                return True
                
            image_indicators = [
                '/thumb/', '/image/', '/photo/', '/avatar/',
                '/cover/', '/story/', '/media/', '/content/', '/assets/',
            ]

            if any(domain in netloc for domain in self.trusted_image_domains):
                # For known image domains, check if path suggests an image
                if any(indicator in path for indicator in image_indicators):
                    return True
                # Or if no clear path indicator, still allow it for these domains
                return True
            
            # Check for other CDN/gallery domains that might serve images
            cdn_patterns = ['cdn.', 'gallery.', 'images.', 'static.', 'media.']
            if any(pattern in netloc for pattern in cdn_patterns):
                # For CDN domains, be more lenient
                return True
                
            # Check path for image indicators
            if any(indicator in path for indicator in image_indicators):
                return True
            
            # Be more strict - if it doesn't match any patterns, reject it
            logger.debug(f"URL validation: rejecting URL that doesn't match image patterns: {url}")
            return False
            
        except Exception as e:
            logger.error(f"Error validating image URL {url}: {e}")
            return False  # When in doubt, reject it
    
    def _extract_urls_from_text(self, text: str) -> List[str]:
        """
        Extract URLs from text using sophisticated pattern matching.
        
        Args:
            text: Text to extract URLs from
            
        Returns:
            List of extracted URLs
        """
        # Remove escape characters
        unescaped_text = text.replace('\\/', '/').replace('\\"', '"')
        
        # Split into lines to check for comments
        lines = unescaped_text.split('\n')
        filtered_lines = []
        
        for line in lines:
            # Skip comment lines entirely
            stripped = line.strip()
            if stripped.startswith('#'):
                continue
            
            # For lines with inline comments, remove the comment part
            if '# ' in line:
                comment_pos = line.find('# ')
                line = line[:comment_pos]
            
            filtered_lines.append(line)
        
        # Rejoin the filtered text
        filtered_text = '\n'.join(filtered_lines)
        
        # Enhanced URL pattern to better match URLs in text
        enhanced_url_pattern = re.compile(r'https?://[^\s<>"\',)]+|www\.[^\s<>"\',)]+')
        
        # Find all URLs in the filtered text
        found_urls = enhanced_url_pattern.findall(filtered_text)
        
        # Normalize all found URLs
        return self._normalize_urls(found_urls)
    
    def _extract_urls_from_json(self, data: Any) -> List[str]:
        """
        Extract URLs from any JSON data structure.
        
        Args:
            data: JSON data (dict, list, or scalar)
            
        Returns:
            List of extracted URLs
        """
        urls = []
        
        # If data is a string, extract URLs from it
        if isinstance(data, str):
            urls.extend(self._extract_urls_from_text(data))
        
        # If data is a dictionary, recursively extract URLs from values
        elif isinstance(data, dict):
            for key, value in data.items():
                logger.debug(f"Processing dict key: {key}")
                urls.extend(self._extract_urls_from_json(value))
        
        # If data is a list, recursively extract URLs from each item
        elif isinstance(data, list):
            logger.debug(f"Processing list with {len(data)} items")
            for i, item in enumerate(data):
                logger.debug(f"Processing list item {i}")
                urls.extend(self._extract_urls_from_json(item))
        
        return urls
    
    def _normalize_urls(self, urls: List[str]) -> List[str]:
        """
        Normalize a list of URLs.
        
        Args:
            urls: List of URLs to normalize
            
        Returns:
            List of normalized URLs
        """
        normalized = []
        seen = set()
        
        logger.debug(f"Normalizing {len(urls)} URLs")
        
        for url in urls:
            # Remove any trailing commas and quotes
            original_url = url
            url = url.strip().rstrip(',').strip('"\'')
            
            # Fix URLs that start with www.
            if url.startswith('www.'):
                url = 'https://' + url
            
            # Fix malformed URLs with single slash after scheme
            url = re.sub(r'^(https?):/([^/])', r'\1://\2', url)
            
            # Parse and normalize URL
            try:
                parsed = urlparse(url)
            except Exception as e:
                logger.debug(f"Failed to parse URL {url}: {e}")
                continue
            
            # Skip URLs without scheme or netloc
            if not all([parsed.scheme, parsed.netloc]):
                logger.debug(f"Skipping URL without scheme/netloc: {url}")
                continue
            
            # Skip non-HTTP(S) URLs
            if parsed.scheme not in ('http', 'https'):
                logger.debug(f"Skipping non-HTTP(S) URL: {url}")
                continue
            
            # Validate as image URL (includes blocked-domain filtering)
            if not self._is_valid_image_url(url):
                logger.debug(f"Skipping non-image URL: {url}")
                continue
            
            # Skip duplicates
            if url in seen:
                logger.debug(f"Skipping duplicate URL: {url}")
                continue
                
            seen.add(url)
            normalized.append(url)
            logger.debug(f"Added URL: {url}")
        
        logger.info(f"Normalized {len(normalized)} URLs from {len(urls)} candidates")
        return normalized

    def _transform_url(self, url: str, is_comparison: bool = False) -> Optional[str]:
        """
        Transform URL based on whether it's an original or comparison URL.
        
        Args:
            url: Original URL
            is_comparison: Whether this is a comparison URL
            
        Returns:
            Transformed URL or None if transformation fails
        """
        try:
            # Parse URL
            parsed = urlparse(url)
            logger.debug(f"Transforming URL: {url}")
            logger.debug(f"Parsed components: scheme={parsed.scheme}, netloc={parsed.netloc}, path={parsed.path}")
            
            # For comparison URLs, use comparison host if specified, otherwise use original host
            if is_comparison:
                if self.comparison_host:
                    domain = self.comparison_host
                else:
                    # No comparison host specified, use original host (no transformation)
                    return url
            # For original URLs, use original cloud domain if request_cloud_urls is True
            elif self.request_cloud_urls:
                domain = self.original_cloud_domain
            else:
                return url
            
            # Get the path without any domain prefix
            path = parsed.path
            if path.startswith(f'/{parsed.netloc}'):
                path = path[len(parsed.netloc)+1:]
            path = path.lstrip('/')
            
            # Try HTTPS first
            new_url = f"https://{domain}/{path}"
            if parsed.query:
                new_url += f"?{parsed.query}"
            is_valid, working_url = self._validate_url_availability(new_url)
            if is_valid:
                return working_url
            
            # Try HTTP if HTTPS fails
            http_url = f"http://{domain}/{path}"
            if parsed.query:
                http_url += f"?{parsed.query}"
            is_valid, working_url = self._validate_url_availability(http_url)
            if is_valid:
                return working_url
            
            # If both fail, return HTTPS version
            logger.warning(f"Could not validate transformed URL availability: {new_url}")
            return new_url
            
        except Exception as e:
            logger.error(f"Error transforming URL {url}: {e}")
            return None
    
    def get_comparison_headers(self) -> Dict[str, str]:
        """
        Get headers for comparison requests.
        
        Returns:
            Dictionary of headers to use for comparison requests
        """
        # Start with common headers
        headers = self.request_config.get('headers', {}).get('webp', {}).copy()
        
        # Add comparison-specific headers
        headers.update(self.comparison_headers)
        
        logger.debug(f"Comparison request headers: {headers}")
        
        return headers
    
    def process_url(
        self,
        url: str,
        is_comparison: bool = False
    ) -> Optional[str]:
        """
        Process and validate a URL.
        
        Args:
            url: URL to process
            is_comparison: Whether this is a comparison URL
            
        Returns:
            Processed URL or None if invalid
        """
        try:
            # Normalize URL
            url = self._normalize_url(url)
            
            # Validate as image URL (includes blocked-domain filtering and PDF rejection)
            if not self._is_valid_image_url(url):
                logger.debug(f"Skipping non-image URL: {url}")
                return None
            
            # Transform URL
            transformed = self._transform_url(url, is_comparison)
            if not transformed:
                logger.error(f"Failed to transform URL: {url}")
                return None
            
            logger.debug(f"Processed URL: {url} -> {transformed} (is_comparison={is_comparison})")
            return transformed
            
        except Exception as e:
            logger.error(f"Error processing URL {url}: {e}")
            return None
    
    def process_urls(
        self,
        urls: List[str],
        is_comparison: bool = False
    ) -> Dict[str, str]:
        """
        Process multiple URLs.
        
        Args:
            urls: List of URLs to process
            is_comparison: Whether these are comparison URLs
            
        Returns:
            Dictionary mapping original URLs to processed URLs
        """
        results = {}
        for url in urls:
            try:
                processed = self.process_url(url, is_comparison)
                if processed:
                    results[url] = processed
                else:
                    logger.warning(f"Skipping invalid URL: {url}")
            except Exception as e:
                logger.error(f"Error processing URL {url}: {e}")
        
        return results
    
    def extract_urls_from_file(self, file_path: Path) -> List[str]:
        """
        Extract URLs from a file using sophisticated parsing.
        
        Args:
            file_path: Path to file containing URLs
            
        Returns:
            List of extracted URLs
        """
        urls = []
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            logger.debug(f"Read file content: {len(content)} characters")
            logger.debug(f"File content preview: {content[:200]}...")
            
            # Try to parse as JSON first (for structured data)
            try:
                json_data = json.loads(content)
                logger.debug("Successfully parsed file as JSON")
                urls.extend(self._extract_urls_from_json(json_data))
                if urls:
                    logger.info(f"Extracted {len(urls)} URLs from JSON file")
                    return urls
            except json.JSONDecodeError:
                logger.debug("File is not valid JSON, trying text extraction")
            
            # Try both simple line parsing and text pattern extraction
            lines = content.strip().split('\n')
            simple_urls = []
            text_urls = []
            
            # First try simple line-by-line for clean URL lists
            for line in lines:
                # Skip comment lines
                stripped_line = line.strip()
                if stripped_line.startswith('#'):
                    continue
                    
                # Strip whitespace, quotes, and commas from the URL
                url = stripped_line.strip('"\',')
                if url and not url.startswith('#') and ('http' in url or 'www.' in url):
                    # Check if line contains only URL (simple format)
                    line_words = stripped_line.split()
                    if len(line_words) == 1:  # Single URL on line
                        simple_urls.append(url)
            
            # Also try text pattern extraction for embedded URLs
            text_urls = self._extract_urls_from_text(content)
            
            # Combine both methods, removing duplicates
            all_urls = simple_urls + text_urls
            if all_urls:
                # Validate and normalize all URLs
                urls.extend(self._normalize_urls(all_urls))
                logger.info(f"Extracted {len(urls)} URLs from combined parsing (simple: {len(simple_urls)}, text: {len(text_urls)})")
            else:
                logger.warning("No URLs found in file")
            
        except Exception as e:
            logger.error(f"Error reading URL file {file_path}: {e}")
            
        return urls
    
    def _normalize_url_fast(self, url: str) -> str:
        """
        Normalize URL format without expensive validation.
        
        Args:
            url: URL to normalize
            
        Returns:
            Normalized URL
        """
        # Remove any whitespace
        url = url.strip()
        
        # Parse URL to check if it already has a scheme
        parsed = urlparse(url)
        if parsed.scheme:
            return url
        else:
            # Default to HTTPS if no scheme
            return f"http://{url}"
    
    def _transform_url_fast(self, url: str, is_comparison: bool = False) -> Optional[str]:
        """
        Transform URL based on whether it's an original or comparison URL without validation.
        
        Args:
            url: Original URL
            is_comparison: Whether this is a comparison URL
            
        Returns:
            Transformed URL or None if transformation fails
        """
        try:
            # Parse URL
            parsed = urlparse(url)
            logger.debug(f"Transforming URL: {url}")
            logger.debug(f"Parsed components: scheme={parsed.scheme}, netloc={parsed.netloc}, path={parsed.path}")
            
            # For comparison URLs, use comparison host if specified, otherwise use original host
            if is_comparison:
                if self.comparison_host:
                    domain = self.comparison_host
                else:
                    # No comparison host specified, use original host (no transformation)
                    return url
            # For original URLs, use original cloud domain if request_cloud_urls is True
            elif self.request_cloud_urls:
                domain = self.original_cloud_domain
            else:
                return url
            
            # Get the path without any domain prefix
            path = parsed.path
            if path.startswith(f'/{parsed.netloc}'):
                path = path[len(parsed.netloc)+1:]
            path = path.lstrip('/')
            
            # Determine protocol based on configuration
            force_protocol = self.request_config.get('force_protocol')
            if force_protocol:
                protocol = force_protocol
            else:
                # Default to HTTPS
                protocol = 'https'
            
            # Construct new URL
            new_url = f"{protocol}://{domain}/{path}"
            if parsed.query:
                new_url += f"?{parsed.query}"
            
            logger.debug(f"Transformed URL: {new_url}")
            return new_url
            
        except Exception as e:
            logger.error(f"Error transforming URL {url}: {e}")
            return None

    def process_url_fast(
        self,
        url: str,
        is_comparison: bool = False
    ) -> Optional[str]:
        """
        Process a URL quickly without expensive validation.
        
        Args:
            url: URL to process
            is_comparison: Whether this is a comparison URL
            
        Returns:
            Processed URL or None if invalid
        """
        try:
            # Normalize URL
            url = self._normalize_url_fast(url)
            
            # Validate as image URL (includes blocked-domain filtering and PDF rejection)
            if not self._is_valid_image_url(url):
                logger.debug(f"Skipping non-image URL: {url}")
                return None
            
            # Transform URL
            transformed = self._transform_url_fast(url, is_comparison)
            if not transformed:
                logger.error(f"Failed to transform URL: {url}")
                return None
            
            logger.debug(f"Processed URL: {url} -> {transformed} (is_comparison={is_comparison})")
            return transformed
            
        except Exception as e:
            logger.error(f"Error processing URL {url}: {e}")
            return None 