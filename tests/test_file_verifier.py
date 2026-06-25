"""
Tests for file verification functionality.
"""
import pytest
from unittest.mock import Mock, patch
from pathlib import Path

from src.file_verifier import (
    FileAccessChecker, 
    FileAccessResult,
    ContentInfo,
    FailureAnalysis,
    ProcessingMode
)
from src.api_client import RequestResult


class TestFileAccessChecker:
    """Test FileAccessChecker functionality."""
    
    @pytest.fixture
    def config(self):
        """Basic configuration for testing."""
        return {
            'file_verification': {
                'enabled': True,
                'auto_mode': False,
                'max_download_size': 1024,
                'use_head_requests': True,
                'content_type_filters': ['image/*', 'video/*'],
                'image_extensions': ['jpg', 'jpeg', 'png', 'gif', 'webp']
            }
        }
    
    @pytest.fixture
    def file_checker(self, config):
        """Create FileAccessChecker instance."""
        return FileAccessChecker(config)
    
    def test_determine_processing_mode_image_extension(self, file_checker):
        """Test processing mode determination for image extensions."""
        file_checker.file_config['auto_mode'] = True
        
        # Test image extensions
        image_urls = [
            'https://example.com/photo.jpg',
            'https://example.com/image.jpeg',
            'https://example.com/thumb.png',
            'https://example.com/animation.gif',
            'https://example.com/modern.webp'
        ]
        
        for url in image_urls:
            mode = file_checker.determine_processing_mode(url)
            assert mode == ProcessingMode.IMAGE_COMPARISON
    
    def test_determine_processing_mode_non_image_extension(self, file_checker):
        """Test processing mode determination for non-image extensions."""
        file_checker.file_config['auto_mode'] = True
        
        # Test non-image extensions
        non_image_urls = [
            'https://example.com/document.pdf',
            'https://example.com/video.mp4',
            'https://example.com/archive.zip',
            'https://example.com/data.json'
        ]
        
        for url in non_image_urls:
            mode = file_checker.determine_processing_mode(url)
            assert mode == ProcessingMode.FILE_VERIFICATION
    
    def test_determine_processing_mode_no_extension(self, file_checker):
        """Test processing mode determination for URLs without extension."""
        file_checker.file_config['auto_mode'] = True
        
        # URLs without clear extensions
        ambiguous_urls = [
            'https://example.com/api/endpoint',
            'https://example.com/path/to/resource',
            'https://example.com/'
        ]
        
        for url in ambiguous_urls:
            mode = file_checker.determine_processing_mode(url)
            assert mode == ProcessingMode.FILE_VERIFICATION
    
    def test_determine_processing_mode_explicit_settings(self, file_checker):
        """Test processing mode determination with explicit settings (not auto mode)."""
        # When auto_mode is False, should use explicit enabled setting
        file_checker.file_config['auto_mode'] = False
        file_checker.file_config['enabled'] = True
        
        mode = file_checker.determine_processing_mode('https://example.com/photo.jpg')
        assert mode == ProcessingMode.FILE_VERIFICATION
        
        file_checker.file_config['enabled'] = False
        mode = file_checker.determine_processing_mode('https://example.com/video.mp4')
        assert mode == ProcessingMode.IMAGE_COMPARISON
    
    def test_should_verify_content_type_no_filters(self, file_checker):
        """Test content type verification with no filters."""
        file_checker.file_config['content_type_filters'] = []
        
        # Should verify all content types when no filters are specified
        assert file_checker.should_verify_content_type('image/jpeg')
        assert file_checker.should_verify_content_type('video/mp4')
        assert file_checker.should_verify_content_type('application/pdf')
    
    def test_should_verify_content_type_with_filters(self, file_checker):
        """Test content type verification with filters."""
        file_checker.file_config['content_type_filters'] = ['image/*', 'video/mp4']
        
        # Should match wildcard patterns
        assert file_checker.should_verify_content_type('image/jpeg')
        assert file_checker.should_verify_content_type('image/png')
        
        # Should match exact patterns
        assert file_checker.should_verify_content_type('video/mp4')
        
        # Should not match unspecified types
        assert not file_checker.should_verify_content_type('video/avi')
        assert not file_checker.should_verify_content_type('application/pdf')
    
    def test_analyze_content_info_success(self, file_checker):
        """Test content info analysis for successful request."""
        result = RequestResult(
            success=True,
            data=b'\xFF\xD8\xFF\xE0\x00\x10JFIF',  # JPEG signature
            content_type='image/jpeg',
            status_code=200,
            headers={'content-length': '12345', 'content-disposition': 'attachment; filename="test.jpg"'},
            error=None,
            elapsed_time=1.5,
            url='https://example.com/image.jpg'
        )
        
        info = file_checker.analyze_content_info(result)
        
        assert info.content_type == 'image/jpeg'
        assert info.content_length == 12345
        assert info.is_likely_file == True
        assert info.file_signature == 'JPEG'
        assert info.filename == 'test.jpg'
    
    def test_analyze_failure_404(self, file_checker):
        """Test failure analysis for 404 error."""
        result = RequestResult(
            success=False,
            data=None,
            content_type='text/html',
            status_code=404,
            headers={},
            error='Not Found',
            elapsed_time=0.5
        )
        
        analysis = file_checker.analyze_failure(result)
        
        assert analysis.is_404 == True
        assert analysis.is_redirect == False
        assert analysis.is_html_error == True
        assert analysis.error_description == "File not found (404)"
    
    def test_analyze_failure_redirect(self, file_checker):
        """Test failure analysis for redirect."""
        result = RequestResult(
            success=False,
            data=None,
            content_type='text/html',
            status_code=302,
            headers={'location': 'https://example.com/redirect'},
            error='Redirect',
            elapsed_time=0.3
        )
        
        analysis = file_checker.analyze_failure(result)
        
        assert analysis.is_redirect == True
        assert analysis.is_404 == False
        assert analysis.error_description == "Redirect response (302)"
    
    def test_analyze_failure_ssl_error(self, file_checker):
        """Test failure analysis for SSL error."""
        result = RequestResult(
            success=False,
            data=None,
            content_type=None,
            status_code=0,
            headers={},
            error='SSL handshake failed',
            elapsed_time=5.0
        )
        
        analysis = file_checker.analyze_failure(result)
        
        assert analysis.is_ssl_error == True
        assert analysis.is_timeout == False
        assert analysis.error_description == "SSL/TLS error"
    
    def test_verify_file_access_both_successful(self, file_checker):
        """Test file access verification when both files are accessible."""
        original_result = RequestResult(
            success=True,
            data=b'\xFF\xD8\xFF\xE0',
            content_type='image/jpeg',
            status_code=200,
            headers={'content-length': '1000'},
            error=None,
            elapsed_time=1.0
        )
        
        comparison_result = RequestResult(
            success=True,
            data=b'\xFF\xD8\xFF\xE0',
            content_type='image/jpeg',
            status_code=200,
            headers={'content-length': '1000'},
            error=None,
            elapsed_time=1.2
        )
        
        result = file_checker.verify_file_access(original_result, comparison_result)
        
        assert result.original_accessible == True
        assert result.comparison_accessible == True
        assert result.content_type_match == True
        assert result.size_comparison['size_match'] == True
    
    def test_verify_file_access_content_type_mismatch(self, file_checker):
        """Test file access verification with content type mismatch."""
        original_result = RequestResult(
            success=True,
            data=b'\xFF\xD8\xFF\xE0',
            content_type='image/jpeg',
            status_code=200,
            headers={'content-length': '1000'},
            error=None,
            elapsed_time=1.0
        )
        
        comparison_result = RequestResult(
            success=True,
            data=b'%PDF-1.4',
            content_type='application/pdf',
            status_code=200,
            headers={'content-length': '2000'},
            error=None,
            elapsed_time=1.2
        )
        
        result = file_checker.verify_file_access(original_result, comparison_result)
        
        assert result.original_accessible == True
        assert result.comparison_accessible == True
        assert result.content_type_match == False
        assert result.size_comparison['size_match'] == False
    
    def test_verify_file_access_original_failed(self, file_checker):
        """Test file access verification when original file fails."""
        original_result = RequestResult(
            success=False,
            data=None,
            content_type=None,
            status_code=404,
            headers={},
            error='Not found',
            elapsed_time=0.5
        )
        
        comparison_result = RequestResult(
            success=True,
            data=b'\xFF\xD8\xFF\xE0',
            content_type='image/jpeg',
            status_code=200,
            headers={'content-length': '1000'},
            error=None,
            elapsed_time=1.2
        )
        
        result = file_checker.verify_file_access(original_result, comparison_result)
        
        assert result.original_accessible == False
        assert result.comparison_accessible == True
        assert result.content_type_match == False
        assert 'original' in result.error_details
    
    def test_detect_file_signature(self, file_checker):
        """Test file signature detection."""
        # Test various file signatures
        test_cases = [
            (b'\xFF\xD8\xFF', 'JPEG'),
            (b'\x89PNG\r\n\x1a\n', 'PNG'),
            (b'GIF87a', 'GIF87a'),
            (b'GIF89a', 'GIF89a'),
            (b'%PDF', 'PDF'),
            (b'PK\x03\x04', 'ZIP/Office'),
            (b'unknown', None)
        ]
        
        for data, expected in test_cases:
            result = file_checker._detect_file_signature(data)
            assert result == expected
    
    def test_is_likely_file_html_content(self, file_checker):
        """Test file likelihood detection for HTML content."""
        result = RequestResult(
            success=True,
            data=b'<html><body>Error</body></html>',
            content_type='text/html',
            status_code=200,
            headers={'content-length': '100'},
            error=None,
            elapsed_time=1.0
        )
        
        is_file = file_checker._is_likely_file(result)
        assert is_file == False
    
    def test_is_likely_file_image_content(self, file_checker):
        """Test file likelihood detection for image content."""
        result = RequestResult(
            success=True,
            data=b'\xFF\xD8\xFF\xE0',
            content_type='image/jpeg',
            status_code=200,
            headers={'content-length': '10000'},
            error=None,
            elapsed_time=1.0
        )
        
        is_file = file_checker._is_likely_file(result)
        assert is_file == True
    
    def test_compare_sizes(self, file_checker):
        """Test size comparison functionality."""
        original_info = ContentInfo(
            content_type='image/jpeg',
            content_length=1000,
            is_likely_file=True,
            file_signature='JPEG',
            filename='original.jpg'
        )
        
        comparison_info = ContentInfo(
            content_type='image/jpeg',
            content_length=1200,
            is_likely_file=True,
            file_signature='JPEG',
            filename='comparison.jpg'
        )
        
        comparison = file_checker._compare_sizes(original_info, comparison_info)
        
        assert comparison['original_size'] == 1000
        assert comparison['comparison_size'] == 1200
        assert comparison['size_match'] == False
        assert comparison['size_difference'] == 200
        assert comparison['size_difference_percent'] == 20.0 