"""
API client for handling HTTP requests and image downloads.
"""
import time
from pathlib import Path
from typing import Optional, Dict, Any, Tuple, List
from dataclasses import dataclass
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from queue import Queue
import threading

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import urllib3

from config.settings import CONFIG
from src.logger import logger

# Disable SSL verification warnings
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

@dataclass
class RequestResult:
    """Results of an HTTP request."""
    success: bool
    data: Optional[bytes]
    content_type: Optional[str]
    status_code: int
    headers: Dict[str, str]
    error: Optional[str]
    elapsed_time: float = 0.0  # Request time in seconds
    url: str = ""  # Original URL for tracking

def append_params_to_url(url: str, params: dict) -> str:
    if not params:
        return url
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    for k, v in params.items():
        query[k] = [v]
    new_query = urlencode(query, doseq=True)
    new_url = urlunparse(parsed._replace(query=new_query))
    logger.debug(f"Appended params to URL: {new_url}")
    return new_url

class APIClient:
    """Handles HTTP requests and image downloads with retry logic and parallel processing."""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the API client.
        
        Args:
            config: Optional configuration override
        """
        self.config = config or CONFIG
        self.request_config = self.config['request']
        self.headers = self.config['headers']
        
        # Set up session with retry logic
        self.session = requests.Session()
        retry_strategy = Retry(
            total=self.request_config['max_retries'],
            backoff_factor=0.5,
            status_forcelist=[502, 503, 504]
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)
        
        # Disable SSL verification for development environments
        self.session.verify = False  # Always disable SSL verification for now
        
        # Thread-safe counter for tracking progress
        self._download_counter = 0
        self._download_lock = threading.Lock()
        
        logger.debug("API client initialized with SSL verification disabled")
    
    def _get_headers(self, url: str, use_webp: bool = True, is_comparison: bool = False) -> Dict[str, str]:
        """
        Get appropriate headers for the request.
        
        Args:
            url: Target URL
            use_webp: Whether to use WebP headers
            is_comparison: Whether this is for a comparison URL
            
        Returns:
            Dictionary of headers
        """
        headers = {}
        
        # Add appropriate Accept header
        if use_webp and self.request_config['webp_enabled']:
            headers.update(self.headers['webp_accept'])
        else:
            headers.update(self.headers['jpeg_accept'])
        
        # Add cache control headers if needed
        if self.request_config['invalidate_cache']:
            headers['Cache-Control'] = 'no-cache'
            headers['Pragma'] = 'no-cache'
        
        # Add modified headers (common to both)
        headers.update(self.headers['modified_headers'])
        
        # Add request-type specific headers
        if is_comparison:
            # Add comparison-specific headers
            comparison_headers = self.headers.get('comparison_headers', {})
            headers.update(comparison_headers)
            
            # Add comparison headers from request config (e.g., cloud-channel)
            config_comparison_headers = self.request_config.get('comparison', {}).get('headers', {})
            headers.update(config_comparison_headers)
        else:
            # Add original-specific headers
            original_headers = self.headers.get('original_headers', {})
            headers.update(original_headers)
        
        logger.debug(f"Final request headers ({'comparison' if is_comparison else 'original'}): {headers}")
        
        return headers
    
    def _validate_url(self, url: str) -> Tuple[bool, Optional[str]]:
        """
        Validate URL format and scheme.
        
        Args:
            url: URL to validate
            
        Returns:
            Tuple of (is_valid, error_message)
        """
        try:
            result = urlparse(url)
            if not all([result.scheme, result.netloc]):
                return False, "Invalid URL format"
            if result.scheme not in ('http', 'https'):
                return False, f"Unsupported URL scheme: {result.scheme}"
            return True, None
        except Exception as e:
            return False, f"URL validation error: {e}"
    
    def _is_image_content(self, content_type: str) -> bool:
        """
        Check if content type is an image.
        
        Args:
            content_type: Content type header value
            
        Returns:
            True if content type is an image
        """
        return content_type.startswith('image/')
    
    def _download_worker(self, url: str, use_webp: bool = True, is_comparison: bool = False) -> RequestResult:
        """
        Worker function for downloading a single image.
        
        Args:
            url: Image URL to download
            use_webp: Whether to request WebP version
            is_comparison: Whether this is for a comparison URL
            
        Returns:
            RequestResult with download status and data
        """
        try:
            result = self.download_image(url, use_webp, is_comparison=is_comparison)
            result.url = url  # Store original URL in result
            
            # Update progress counter
            with self._download_lock:
                self._download_counter += 1
                current = self._download_counter
                
            # Log progress
            if result.success:
                logger.info(
                    f"Downloaded {current}/{self._total_urls}: {url} "
                    f"({len(result.data)/1024:.1f} KB, {result.content_type}, {result.elapsed_time:.2f}s)"
                )
            else:
                logger.error(
                    f"Failed {current}/{self._total_urls}: {url} - {result.error} "
                    f"(Status: {result.status_code}, Time: {result.elapsed_time:.2f}s)"
                )
                
            return result
            
        except Exception as e:
            logger.error(f"Unexpected error in download worker for {url}: {str(e)}", exc_info=True)
            return RequestResult(
                success=False,
                data=None,
                content_type=None,
                status_code=0,
                headers={},
                error=f"Worker error: {str(e)}",
                elapsed_time=0.0,
                url=url
            )

    def download_images_parallel(
        self,
        urls: List[str],
        use_webp: bool = True,
        max_workers: Optional[int] = None,
        batch_size: Optional[int] = None
    ) -> Dict[str, RequestResult]:
        """
        Download multiple images in parallel using a thread pool.
        
        Args:
            urls: List of image URLs
            use_webp: Whether to request WebP versions
            max_workers: Maximum number of parallel workers (default: min(32, len(urls)))
            batch_size: Number of URLs to process in each batch (default: max_workers * 2)
            
        Returns:
            Dictionary mapping URLs to their download results
        """
        # Reset download counter
        self._download_counter = 0
        self._total_urls = len(urls)
        
        # Set default values if not provided
        if max_workers is None:
            max_workers = min(32, len(urls))  # Default to min of 32 or number of URLs
        if batch_size is None:
            batch_size = max_workers * 2  # Process twice as many URLs as workers per batch
            
        logger.info(
            f"Starting parallel download of {len(urls)} images "
            f"with {max_workers} workers (batch size: {batch_size})"
        )
        
        results = {}
        processed_urls = set()
        
        # Process URLs in batches
        for i in range(0, len(urls), batch_size):
            batch_urls = urls[i:i + batch_size]
            batch_results = {}
            
            # Use ThreadPoolExecutor for parallel downloads
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                # Submit download tasks
                future_to_url = {
                    executor.submit(self._download_worker, url, use_webp): url 
                    for url in batch_urls
                }
                
                # Process completed downloads
                for future in as_completed(future_to_url):
                    url = future_to_url[future]
                    try:
                        result = future.result()
                        batch_results[url] = result
                        processed_urls.add(url)
                        
                    except Exception as e:
                        logger.error(f"Error processing download result for {url}: {e}")
                        batch_results[url] = RequestResult(
                            success=False,
                            data=None,
                            content_type=None,
                            status_code=0,
                            headers={},
                            error=f"Result processing error: {str(e)}",
                            elapsed_time=0.0,
                            url=url
                        )
                        processed_urls.add(url)
            
            # Update main results
            results.update(batch_results)
            
            # Log batch progress
            successful = sum(1 for r in batch_results.values() if r.success)
            failed = len(batch_results) - successful
            logger.info(
                f"Batch complete: {successful} successful, {failed} failed "
                f"({len(processed_urls)}/{len(urls)} total processed)"
            )
        
        # Log final summary
        successful = sum(1 for r in results.values() if r.success)
        failed = len(results) - successful
        logger.info(
            f"Download complete. Summary: {successful} successful, {failed} failed "
            f"out of {len(urls)} total"
        )
        
        return results

    def download_image(
        self,
        url: str,
        use_webp: bool = True,
        timeout: Optional[int] = None,
        _initial_start_time: Optional[float] = None,
        is_comparison: bool = False
    ) -> RequestResult:
        """
        Download an image from a URL.
        
        Args:
            url: Image URL
            use_webp: Whether to request WebP version
            timeout: Optional timeout override
            _initial_start_time: Internal parameter to track timing across redirects
            is_comparison: Whether this is for a comparison URL
            
        Returns:
            RequestResult with image data and metadata
        """
        # Track overall timing across redirects
        if _initial_start_time is None:
            _initial_start_time = time.time()
            logger.debug(f"Starting download timer for original URL: {url}")
        
        # Validate URL
        is_valid, error = self._validate_url(url)
        if not is_valid:
            logger.error(f"Invalid URL: {url} - {error}")
            elapsed_time = time.time() - _initial_start_time
            return RequestResult(
                success=False,
                data=None,
                content_type=None,
                status_code=0,
                headers={},
                error=error,
                elapsed_time=elapsed_time
            )
        
        # Prepare request
        headers = self._get_headers(url, use_webp, is_comparison)
        timeout = timeout or self.request_config['timeout']
        
        try:
            logger.debug(f"Preparing request for: {url}")
            logger.debug(f"Headers: {headers}")
            logger.debug(f"Timeout: {timeout}s")
            
            # Start timing the request
            start_time = time.time()
            
            logger.debug(f"Sending request to: {url}")
            response = self.session.get(
                url,
                headers=headers,
                timeout=timeout,
                stream=True,  # Stream response for large files
                verify=self.request_config.get('verify_ssl', True)
            )
            
            logger.debug(f"Received response from: {url} (Status: {response.status_code})")
            
            # Check status code
            response.raise_for_status()
            
            # Get content type
            content_type = response.headers.get('content-type', '').lower()
            logger.debug(f"Content-Type: {content_type}")
            
            comparison_host = self.config.get('request', {}).get('comparison', {}).get('host', '')
            if 'application/json' in content_type and comparison_host and comparison_host in url:
                logger.debug("Detected JSON response from comparison processor host")
                try:
                    json_data = response.json()
                    if 'path' in json_data:
                        image_url = json_data['path']
                        logger.info(f"Found image path in JSON, redirecting to: {image_url}")
                        # Make a new request to the image URL (preserve timing across hops)
                        return self.download_image(image_url, use_webp, timeout, _initial_start_time, is_comparison)
                    else:
                        error = f"No 'path' key found in JSON response: {json_data}"
                        logger.error(f"{error} for URL: {url}")
                        
                        elapsed_time = time.time() - _initial_start_time
                        return RequestResult(
                            success=False,
                            data=None,
                            content_type=content_type,
                            status_code=response.status_code,
                            headers=dict(response.headers),
                            error=error,
                            elapsed_time=elapsed_time
                        )
                except json.JSONDecodeError as e:
                    error = f"Failed to decode JSON response: {e}"
                    logger.error(f"{error} for URL: {url}")
                    
                    elapsed_time = time.time() - _initial_start_time
                    return RequestResult(
                        success=False,
                        data=None,
                        content_type=content_type,
                        status_code=response.status_code,
                        headers=dict(response.headers),
                        error=error,
                        elapsed_time=elapsed_time
                    )
            
            # Handle HTML content with redirect
            if 'html' in content_type:
                logger.debug("Detected HTML response, checking for redirect")
                import re
                
                # Define multiple regex patterns to extract URLs from HTML
                redirect_patterns = [
                    # Original pattern: Redirect to http://...
                    r'Redirect to (http:.*)<\\\/pre>',
                    # Exception pattern: Exception: http://... in file
                    r'Exception: (http:.*) in',
                    # Generic URL pattern in HTML content
                    r'(http[s]?://[^\s<>"\'\\]+\.(?:jpg|jpeg|png|gif|webp|bmp|tiff))',
                ]
                
                redirect_url = None
                for pattern in redirect_patterns:
                    match = re.search(pattern, response.text, re.IGNORECASE)
                    if match:
                        redirect_url = match.group(1)
                        # Clean up escaped characters
                        redirect_url = redirect_url.replace(r'\/', '/')
                        logger.info(f"Found redirect URL using pattern '{pattern}': {redirect_url}")
                        break
                
                if redirect_url:
                    # Make a new request to the redirect URL (preserve timing across hops)
                    return self.download_image(redirect_url, use_webp, timeout, _initial_start_time, is_comparison)
            
            # Verify content type for direct image responses
            if not self._is_image_content(content_type):
                error = f"Invalid content type: {content_type}"
                logger.error(f"{error} for URL: {url}")
                
                elapsed_time = time.time() - _initial_start_time
                return RequestResult(
                    success=False,
                    data=None,
                    content_type=content_type,
                    status_code=response.status_code,
                    headers=dict(response.headers),
                    error=error,
                    elapsed_time=elapsed_time
                )
            
            # Read response data
            logger.debug(f"Reading response data from: {url}")
            data = response.content
            logger.debug(f"Read {len(data)/1024:.1f} KB of data from: {url}")
            
            # Calculate elapsed time after reading content
            elapsed_time = time.time() - _initial_start_time
            
            # Log success
            logger.info(
                f"Successfully downloaded image from {url} "
                f"({len(data)/1024:.1f} KB, {content_type}, {elapsed_time:.2f}s)"
            )
            
            return RequestResult(
                success=True,
                data=data,
                content_type=content_type,
                status_code=response.status_code,
                headers=dict(response.headers),
                error=None,
                elapsed_time=elapsed_time
            )
            
        except requests.exceptions.RequestException as e:
            error = f"Request failed: {e}"
            logger.error(f"{error} for URL: {url}")
            
            # Try HTTP fallback if HTTPS failed and fallback is enabled
            parsed_url = urlparse(url)
            force_protocol = self.request_config.get('force_protocol')
            
            if (parsed_url.scheme == 'https' and 
                not force_protocol and  # Only fallback if no protocol is forced
                not url.startswith('http://') and
                '_initial_start_time' in locals()):
                
                # Try HTTP version
                http_url = url.replace('https://', 'http://', 1)
                logger.info(f"HTTPS failed, trying HTTP fallback: {http_url}")
                
                try:
                    return self.download_image(http_url, use_webp, timeout, _initial_start_time, is_comparison)
                except Exception as fallback_error:
                    logger.error(f"HTTP fallback also failed for {http_url}: {fallback_error}")
            
            # Calculate elapsed time for failed requests
            elapsed_time = time.time() - _initial_start_time if '_initial_start_time' in locals() else 0.0
            
            return RequestResult(
                success=False,
                data=None,
                content_type=None,
                status_code=getattr(e.response, 'status_code', 0) if hasattr(e, 'response') else 0,
                headers=dict(getattr(e.response, 'headers', {})) if hasattr(e, 'response') else {},
                error=error,
                elapsed_time=elapsed_time
            ) 

    def verify_file_access(
        self,
        url: str,
        max_bytes: int = 1024,
        use_head: bool = True,
        is_comparison: bool = False
    ) -> RequestResult:
        """
        Verify file accessibility without downloading full content.
        
        Args:
            url: URL to verify
            max_bytes: Maximum bytes to download for verification
            use_head: Whether to prefer HEAD requests
            is_comparison: Whether this is for a comparison URL
            
        Returns:
            RequestResult with verification status
        """
        logger.debug(f"Verifying file access: {url} (max_bytes={max_bytes}, use_head={use_head})")
        
        if use_head:
            # Try HEAD request first
            head_result = self.head_request(url, is_comparison=is_comparison)
            if head_result.success:
                return head_result
            
            # If HEAD failed but not with 405 (Method Not Allowed), return the error
            if head_result.status_code != 405:
                logger.debug(f"HEAD request failed for {url}, status: {head_result.status_code}")
                return head_result
            
            logger.debug(f"HEAD not supported for {url}, falling back to partial GET")
        
        # Use partial download
        return self.partial_download(url, max_bytes=max_bytes, is_comparison=is_comparison)
    
    def head_request(self, url: str, is_comparison: bool = False) -> RequestResult:
        """
        Perform HEAD request to check file accessibility.
        
        Args:
            url: URL to check
            is_comparison: Whether this is for a comparison URL
            
        Returns:
            RequestResult with HEAD request status
        """
        # Validate URL
        is_valid, error = self._validate_url(url)
        if not is_valid:
            logger.error(f"Invalid URL: {url} - {error}")
            return RequestResult(
                success=False,
                data=None,
                content_type=None,
                status_code=0,
                headers={},
                error=error,
                elapsed_time=0.0
            )
        
        # Prepare request
        headers = self._get_headers(url, use_webp=False, is_comparison=is_comparison)
        timeout = self.request_config['timeout']
        
        try:
            logger.debug(f"Sending HEAD request to: {url}")
            start_time = time.time()
            
            response = self.session.head(
                url,
                headers=headers,
                timeout=timeout,
                verify=self.request_config.get('verify_ssl', True),
                allow_redirects=True
            )
            
            elapsed_time = time.time() - start_time
            
            # Check status code
            response.raise_for_status()
            
            # Get content type
            content_type = response.headers.get('content-type', '').lower()
            
            logger.info(f"HEAD request successful for {url} ({content_type}, {elapsed_time:.2f}s)")
            
            return RequestResult(
                success=True,
                data=b'',  # HEAD requests don't return body
                content_type=content_type,
                status_code=response.status_code,
                headers=dict(response.headers),
                error=None,
                elapsed_time=elapsed_time
            )
            
        except requests.exceptions.RequestException as e:
            elapsed_time = time.time() - start_time if 'start_time' in locals() else 0.0
            error = f"HEAD request failed: {e}"
            logger.error(f"{error} for URL: {url}")
            
            return RequestResult(
                success=False,
                data=None,
                content_type=None,
                status_code=getattr(e.response, 'status_code', 0) if hasattr(e, 'response') else 0,
                headers=dict(getattr(e.response, 'headers', {})) if hasattr(e, 'response') else {},
                error=error,
                elapsed_time=elapsed_time
            )
    
    def partial_download(
        self,
        url: str,
        max_bytes: int = 1024,
        is_comparison: bool = False
    ) -> RequestResult:
        """
        Download partial content to verify file accessibility.
        
        Args:
            url: URL to download
            max_bytes: Maximum bytes to download
            is_comparison: Whether this is for a comparison URL
            
        Returns:
            RequestResult with partial download status
        """
        # Validate URL
        is_valid, error = self._validate_url(url)
        if not is_valid:
            logger.error(f"Invalid URL: {url} - {error}")
            return RequestResult(
                success=False,
                data=None,
                content_type=None,
                status_code=0,
                headers={},
                error=error,
                elapsed_time=0.0
            )
        
        # Prepare request
        headers = self._get_headers(url, use_webp=False, is_comparison=is_comparison)
        headers['Range'] = f'bytes=0-{max_bytes-1}'  # Request partial content
        timeout = self.request_config['timeout']
        
        try:
            logger.debug(f"Sending partial GET request to: {url} (max_bytes={max_bytes})")
            start_time = time.time()
            
            response = self.session.get(
                url,
                headers=headers,
                timeout=timeout,
                stream=True,
                verify=self.request_config.get('verify_ssl', True)
            )
            
            # Accept both 200 (full content) and 206 (partial content) as success
            if response.status_code not in [200, 206]:
                response.raise_for_status()
            
            # Read limited content
            content = b''
            bytes_read = 0
            for chunk in response.iter_content(chunk_size=1024):
                if bytes_read + len(chunk) > max_bytes:
                    # Only take what we need
                    remaining = max_bytes - bytes_read
                    content += chunk[:remaining]
                    break
                content += chunk
                bytes_read += len(chunk)
                if bytes_read >= max_bytes:
                    break
            
            elapsed_time = time.time() - start_time
            
            # Get content type
            content_type = response.headers.get('content-type', '').lower()
            
            logger.info(
                f"Partial download successful for {url} "
                f"({len(content)} bytes, {content_type}, {elapsed_time:.2f}s)"
            )
            
            return RequestResult(
                success=True,
                data=content,
                content_type=content_type,
                status_code=response.status_code,
                headers=dict(response.headers),
                error=None,
                elapsed_time=elapsed_time
            )
            
        except requests.exceptions.RequestException as e:
            elapsed_time = time.time() - start_time if 'start_time' in locals() else 0.0
            error = f"Partial download failed: {e}"
            logger.error(f"{error} for URL: {url}")
            
            return RequestResult(
                success=False,
                data=None,
                content_type=None,
                status_code=getattr(e.response, 'status_code', 0) if hasattr(e, 'response') else 0,
                headers=dict(getattr(e.response, 'headers', {})) if hasattr(e, 'response') else {},
                error=error,
                elapsed_time=elapsed_time
            ) 