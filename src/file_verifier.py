"""
File verification module for checking file accessibility without full downloads.
"""
import re
from dataclasses import dataclass
from typing import Optional, Dict, Any, List, Tuple
from pathlib import Path
from urllib.parse import urlparse
import mimetypes

from src.api_client import RequestResult
from src.logger import logger

@dataclass
class ContentInfo:
    """Information about file content from headers and partial data."""
    content_type: str
    content_length: Optional[int]
    is_likely_file: bool
    file_signature: Optional[str]
    filename: Optional[str]
    
@dataclass 
class FailureAnalysis:
    """Detailed analysis of why file access failed."""
    is_404: bool = False
    is_redirect: bool = False
    is_html_error: bool = False
    is_timeout: bool = False
    is_ssl_error: bool = False
    is_forbidden: bool = False
    error_description: str = ""

@dataclass
class FileAccessResult:
    """Results of file accessibility verification."""
    original_accessible: bool
    comparison_accessible: bool
    content_type_match: bool
    size_comparison: Dict[str, Any]
    error_details: Dict[str, Any]
    original_info: Optional[ContentInfo] = None
    comparison_info: Optional[ContentInfo] = None
    original_failure: Optional[FailureAnalysis] = None
    comparison_failure: Optional[FailureAnalysis] = None

class ProcessingMode:
    """Processing mode constants."""
    IMAGE_COMPARISON = "image_comparison"
    FILE_VERIFICATION = "file_verification"
    AUTO_DETECT = "auto_detect"

class FileAccessChecker:
    """Checks file accessibility and analyzes responses."""
    
    # Common file signatures (magic bytes)
    FILE_SIGNATURES = {
        b'\xFF\xD8\xFF': 'JPEG',
        b'\x89PNG\r\n\x1a\n': 'PNG',
        b'GIF87a': 'GIF87a',
        b'GIF89a': 'GIF89a',
        b'RIFF': 'WebP/WAV/AVI',
        b'\x00\x00\x00\x18ftypmp4': 'MP4',
        b'\x00\x00\x00\x1Cftypmp4': 'MP4',
        b'%PDF': 'PDF',
        b'PK\x03\x04': 'ZIP/Office',
        b'MZ': 'Windows Executable',
    }
    
    def __init__(self, config: Dict[str, Any]):
        """
        Initialize file access checker.
        
        Args:
            config: Configuration dictionary
        """
        self.config = config
        self.file_config = config.get('file_verification', {})
        logger.debug(f"FileAccessChecker initialized with config: {self.file_config}")
    
    def determine_processing_mode(self, url: str) -> str:
        """
        Determine whether to use image comparison or file verification.
        
        Args:
            url: URL to analyze
            
        Returns:
            Processing mode constant
        """
        if not self.file_config.get('auto_mode', False):
            # If not in auto mode, use the explicit setting
            if self.file_config.get('enabled', False):
                return ProcessingMode.FILE_VERIFICATION
            else:
                return ProcessingMode.IMAGE_COMPARISON
        
        # Auto-detect based on file extension
        parsed_url = urlparse(url)
        path = parsed_url.path.lower()
        
        # Extract extension
        if '.' in path:
            extension = path.split('.')[-1]
            image_extensions = self.file_config.get('image_extensions', [])
            
            if extension in image_extensions:
                return ProcessingMode.IMAGE_COMPARISON
            else:
                return ProcessingMode.FILE_VERIFICATION
        
        # If no extension, default to file verification in auto mode
        return ProcessingMode.FILE_VERIFICATION
    
    def should_verify_content_type(self, content_type: str) -> bool:
        """
        Check if content type should be verified based on filters.
        
        Args:
            content_type: Content type to check
            
        Returns:
            True if content type should be verified
        """
        filters = self.file_config.get('content_type_filters', [])
        if not filters:
            return True  # No filters = verify all
        
        content_type_lower = content_type.lower()
        for filter_pattern in filters:
            filter_pattern = filter_pattern.lower()
            if filter_pattern.endswith('*'):
                # Wildcard pattern
                prefix = filter_pattern[:-1]
                if content_type_lower.startswith(prefix):
                    return True
            elif filter_pattern == content_type_lower:
                # Exact match
                return True
        
        return False
    
    def analyze_content_info(self, result: RequestResult) -> ContentInfo:
        """
        Analyze request result to extract content information.
        
        Args:
            result: Request result to analyze
            
        Returns:
            Content information
        """
        content_type = result.content_type or "unknown"
        content_length = None
        
        # Extract content length from headers
        if result.headers:
            content_length_header = result.headers.get('content-length') or result.headers.get('Content-Length')
            if content_length_header:
                try:
                    content_length = int(content_length_header)
                except ValueError:
                    pass
        
        # Determine if it's likely a file vs HTML error page
        is_likely_file = self._is_likely_file(result)
        
        # Detect file signature from partial content
        file_signature = None
        if result.data:
            file_signature = self._detect_file_signature(result.data)
        
        # Extract filename from URL or headers
        filename = self._extract_filename(result)
        
        return ContentInfo(
            content_type=content_type,
            content_length=content_length,
            is_likely_file=is_likely_file,
            file_signature=file_signature,
            filename=filename
        )
    
    def analyze_failure(self, result: RequestResult) -> FailureAnalysis:
        """
        Analyze why file access failed.
        
        Args:
            result: Failed request result
            
        Returns:
            Failure analysis
        """
        error_msg = result.error or ""
        error_lower = error_msg.lower()
        
        analysis = FailureAnalysis()
        analysis.is_404 = result.status_code == 404
        analysis.is_redirect = 300 <= result.status_code < 400
        analysis.is_forbidden = result.status_code == 403
        analysis.is_html_error = self._is_html_content(result.content_type or "")
        analysis.is_timeout = 'timeout' in error_lower
        analysis.is_ssl_error = any(term in error_lower for term in ['ssl', 'certificate', 'handshake'])
        
        # Generate descriptive error message
        if analysis.is_404:
            analysis.error_description = "File not found (404)"
        elif analysis.is_forbidden:
            analysis.error_description = "Access forbidden (403)"
        elif analysis.is_redirect:
            analysis.error_description = f"Redirect response ({result.status_code})"
        elif analysis.is_timeout:
            analysis.error_description = "Request timeout"
        elif analysis.is_ssl_error:
            analysis.error_description = "SSL/TLS error"
        elif analysis.is_html_error:
            analysis.error_description = "HTML error page returned"
        else:
            analysis.error_description = error_msg or f"HTTP {result.status_code}"
        
        return analysis
    
    def verify_file_access(self, original_result: RequestResult, comparison_result: RequestResult) -> FileAccessResult:
        """
        Verify file access for both original and comparison URLs.
        
        Args:
            original_result: Original URL request result
            comparison_result: Comparison URL request result
            
        Returns:
            File access verification result
        """
        # Analyze original result
        original_info = None
        original_failure = None
        if original_result.success:
            original_info = self.analyze_content_info(original_result)
        else:
            original_failure = self.analyze_failure(original_result)
        
        # Analyze comparison result
        comparison_info = None
        comparison_failure = None
        if comparison_result.success:
            comparison_info = self.analyze_content_info(comparison_result)
        else:
            comparison_failure = self.analyze_failure(comparison_result)
        
        # Determine content type match
        content_type_match = False
        if original_info and comparison_info:
            original_type = original_info.content_type.split(';')[0].strip()
            comparison_type = comparison_info.content_type.split(';')[0].strip()
            content_type_match = original_type == comparison_type
        
        # Size comparison
        size_comparison = self._compare_sizes(original_info, comparison_info)
        
        # Error details
        error_details = {}
        if original_failure:
            error_details['original'] = original_failure.error_description
        if comparison_failure:
            error_details['comparison'] = comparison_failure.error_description
        
        return FileAccessResult(
            original_accessible=original_result.success,
            comparison_accessible=comparison_result.success,
            content_type_match=content_type_match,
            size_comparison=size_comparison,
            error_details=error_details,
            original_info=original_info,
            comparison_info=comparison_info,
            original_failure=original_failure,
            comparison_failure=comparison_failure
        )
    
    def _is_likely_file(self, result: RequestResult) -> bool:
        """Check if response is likely a file vs HTML error page."""
        content_type = result.content_type or ""
        
        # If it's HTML, it's likely an error page
        if self._is_html_content(content_type):
            return False
        
        # If it has a clear file content type
        if any(ct in content_type.lower() for ct in [
            'image/', 'video/', 'audio/', 'application/pdf',
            'application/zip', 'application/octet-stream'
        ]):
            return True
        
        # Check file signature if available
        if result.data:
            signature = self._detect_file_signature(result.data)
            if signature:
                return True
        
        # If content length is reasonable for a file
        if result.headers:
            content_length = result.headers.get('content-length')
            if content_length:
                try:
                    length = int(content_length)
                    # Files are usually larger than typical HTML error pages
                    return length > 1024
                except ValueError:
                    pass
        
        return True  # Default to assuming it's a file
    
    def _is_html_content(self, content_type: str) -> bool:
        """Check if content type indicates HTML."""
        return 'text/html' in content_type.lower()
    
    def _detect_file_signature(self, data: bytes) -> Optional[str]:
        """Detect file type from magic bytes."""
        if not data:
            return None
        
        for signature, file_type in self.FILE_SIGNATURES.items():
            if data.startswith(signature):
                return file_type
        
        return None
    
    def _extract_filename(self, result: RequestResult) -> Optional[str]:
        """Extract filename from URL or headers."""
        # Try Content-Disposition header first
        if result.headers:
            disposition = result.headers.get('content-disposition') or result.headers.get('Content-Disposition')
            if disposition:
                match = re.search(r'filename[*]?=([^;]+)', disposition)
                if match:
                    filename = match.group(1).strip().strip('"\'')
                    return filename
        
        # Fall back to URL path
        if hasattr(result, 'url') and result.url:
            parsed = urlparse(result.url)
            if parsed.path:
                return Path(parsed.path).name
        
        return None
    
    def _compare_sizes(self, original_info: Optional[ContentInfo], comparison_info: Optional[ContentInfo]) -> Dict[str, Any]:
        """Compare file sizes between original and comparison."""
        comparison = {
            'original_size': None,
            'comparison_size': None,
            'size_match': False,
            'size_difference': None,
            'size_difference_percent': None
        }
        
        if original_info and original_info.content_length is not None:
            comparison['original_size'] = original_info.content_length
        
        if comparison_info and comparison_info.content_length is not None:
            comparison['comparison_size'] = comparison_info.content_length
        
        if comparison['original_size'] and comparison['comparison_size']:
            orig_size = comparison['original_size']
            comp_size = comparison['comparison_size']
            
            comparison['size_match'] = orig_size == comp_size
            comparison['size_difference'] = abs(orig_size - comp_size)
            
            if orig_size > 0:
                comparison['size_difference_percent'] = (comparison['size_difference'] / orig_size) * 100
        
        return comparison 