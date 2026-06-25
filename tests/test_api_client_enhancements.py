"""
Tests for API client enhancements and new functionality.
"""
import pytest
from unittest.mock import Mock, patch, MagicMock
import time
import requests

from src.api_client import APIClient, RequestResult
from config.settings import CONFIG


class TestHTMLRedirectHandling:
    """Test enhanced HTML redirect pattern matching."""
    
    @pytest.fixture
    def api_client(self):
        """Create APIClient instance."""
        config = CONFIG.copy()
        return APIClient(config)
    
    @patch('src.api_client.requests.Session.get')
    def test_html_redirect_exception_pattern(self, mock_get, api_client):
        """Test extraction of URLs from HTML exception messages."""
        # Mock HTML response with exception pattern
        html_response = Mock()
        html_response.status_code = 200
        html_response.headers = {'content-type': 'text/html'}
        html_response.text = """
        <html>
        <body>
        <h1>Error occurred</h1>
        <p>Exception: http://example.com/redirected-image.jpg in file some_file.php</p>
        </body>
        </html>
        """
        
        # Mock final image response
        image_response = Mock()
        image_response.status_code = 200
        image_response.headers = {'content-type': 'image/jpeg'}
        image_response.content = b'\xFF\xD8\xFF\xE0'  # JPEG signature
        
        mock_get.side_effect = [html_response, image_response]
        
        result = api_client.download_image('https://example.com/initial-url.jpg')
        
        # Should have made two requests: initial HTML + redirected image
        assert mock_get.call_count == 2
        assert result.success == True
        assert result.data == b'\xFF\xD8\xFF\xE0'
    
    @patch('src.api_client.requests.Session.get')
    def test_html_redirect_multiple_patterns(self, mock_get, api_client):
        """Test multiple redirect URL patterns in HTML."""
        test_cases = [
            # Exception pattern
            'Exception: https://cdn.example.com/photo.png in file handler.php',
            
            # Generic image URL pattern
            'Found image at https://files.example.com/thumb.gif for processing',
            
            # URL with query parameters
            'Debug URL: https://media.example.com/image.webp?v=1&debug=true available'
        ]
        
        for html_content in test_cases:
            html_response = Mock()
            html_response.status_code = 200
            html_response.headers = {'content-type': 'text/html'}
            html_response.text = html_content
            
            image_response = Mock()
            image_response.status_code = 200
            image_response.headers = {'content-type': 'image/jpeg'}
            image_response.content = b'\xFF\xD8\xFF\xE0'
            
            mock_get.side_effect = [html_response, image_response]
            
            result = api_client.download_image('https://example.com/test.jpg')
            
            # Should successfully redirect and download
            assert result.success == True
            mock_get.reset_mock()
    
    @patch('src.api_client.requests.Session.get')
    def test_html_redirect_no_match(self, mock_get, api_client):
        """Test HTML content with no redirect URLs."""
        html_response = Mock()
        html_response.status_code = 200
        html_response.headers = {'content-type': 'text/html'}
        html_response.text = """
        <html>
        <body>
        <h1>Regular page content</h1>
        <p>No redirects here!</p>
        </body>
        </html>
        """
        
        mock_get.return_value = html_response
        
        result = api_client.download_image('https://example.com/test.jpg')
        
        # Should fail because it's HTML but not a valid image
        assert result.success == False
        assert 'Invalid content type' in result.error
    
    @patch('src.api_client.requests.Session.get')
    def test_html_redirect_with_query_params(self, mock_get, api_client):
        """Test HTML redirect URL extraction with query parameters."""
        html_response = Mock()
        html_response.status_code = 200
        html_response.headers = {'content-type': 'text/html'}
        html_response.text = 'Exception: https://example.com/image.jpg?debug=1&v=2 in file handler.php'
        
        image_response = Mock()
        image_response.status_code = 200
        image_response.headers = {'content-type': 'image/jpeg'}
        image_response.content = b'\xFF\xD8\xFF\xE0'
        
        mock_get.side_effect = [html_response, image_response]
        
        result = api_client.download_image('https://example.com/test.jpg')
        
        # Should successfully extract URL with query params and redirect
        assert result.success == True
        assert mock_get.call_count == 2


class TestCumulativeTiming:
    """Test cumulative timing across redirect hops."""
    
    @pytest.fixture
    def api_client(self):
        """Create APIClient instance."""
        config = CONFIG.copy()
        return APIClient(config)
    
    @patch('src.api_client.requests.Session.get')
    def test_cumulative_timing_through_redirects(self, mock_get, api_client):
        """Test that timing is cumulative across JSON redirects from comparison host."""
        initial_response = Mock()
        initial_response.status_code = 200
        initial_response.headers = {'content-type': 'application/json'}
        initial_response.json.return_value = {
            'path': 'https://example.com/final-image.jpg'
        }

        final_response = Mock()
        final_response.status_code = 200
        final_response.headers = {'content-type': 'image/jpeg'}
        final_response.content = b'\xFF\xD8\xFF\xE0'

        mock_get.side_effect = [initial_response, final_response]

        from itertools import chain, repeat

        times = chain([0.0, 1.0, 2.0, 3.0], repeat(3.0))

        def mock_time():
            return next(times)

        with patch('time.time', side_effect=mock_time):
            result = api_client.download_image(
                'https://processor.demo-cdn.local/api/image?id=123',
                is_comparison=True,
            )

        assert result.success
        assert result.elapsed_time == 3.0
    
    @patch('src.api_client.requests.Session.get')
    def test_timing_preserved_through_recursive_calls(self, mock_get, api_client):
        """Test that _initial_start_time parameter preserves timing through recursion."""
        # This is testing the internal implementation where _initial_start_time
        # is passed through recursive calls to maintain cumulative timing
        
        # Mock HTML response with redirect
        html_response = Mock()
        html_response.status_code = 200
        html_response.headers = {'content-type': 'text/html'}
        html_response.text = 'Exception: https://example.com/final.jpg in file handler.php'
        
        # Mock final image response
        image_response = Mock()
        image_response.status_code = 200
        image_response.headers = {'content-type': 'image/jpeg'}
        image_response.content = b'\xFF\xD8\xFF\xE0'
        
        mock_get.side_effect = [html_response, image_response]
        
        # Simulate timing where initial start was 2 seconds ago
        start_time = time.time() - 2.0
        
        # Test the internal method with _initial_start_time parameter
        result = api_client.download_image(
            'https://example.com/redirect-url.jpg',
            _initial_start_time=start_time
        )
        
        # Should include the initial 2 seconds plus processing time
        assert result.elapsed_time >= 2.0


class TestFileVerificationMethods:
    """Test new file verification methods in APIClient."""
    
    @pytest.fixture
    def api_client(self):
        """Create APIClient instance."""
        config = CONFIG.copy()
        return APIClient(config)
    
    @patch('src.api_client.requests.Session.head')
    def test_head_request_success(self, mock_head, api_client):
        """Test successful HEAD request."""
        # Mock successful HEAD response
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {
            'content-type': 'image/jpeg',
            'content-length': '12345'
        }
        mock_head.return_value = mock_response
        
        result = api_client.head_request('https://example.com/test.jpg')
        
        assert result.success == True
        assert result.status_code == 200
        assert result.content_type == 'image/jpeg'
        assert result.data == b''  # HEAD requests don't return body
        assert 'content-length' in result.headers
    
    @patch('src.api_client.requests.Session.head')
    def test_head_request_method_not_allowed(self, mock_head, api_client):
        """Test HEAD request when method is not allowed."""
        # Mock 405 Method Not Allowed response with exception
        exception = requests.exceptions.HTTPError("405 Method Not Allowed")
        mock_response = Mock()
        mock_response.status_code = 405
        mock_response.headers = {}
        exception.response = mock_response
        mock_head.side_effect = exception
        
        result = api_client.head_request('https://example.com/test.jpg')
        
        assert result.success == False
        assert result.status_code == 405
    
    @patch('src.api_client.requests.Session.get')
    def test_partial_download(self, mock_get, api_client):
        """Test partial download with range headers."""
        # Mock partial content response
        mock_response = Mock()
        mock_response.status_code = 206  # Partial Content
        mock_response.headers = {
            'content-type': 'image/jpeg',
            'content-range': 'bytes 0-1023/50000'
        }
        content_data = b'\xFF\xD8\xFF\xE0' + b'\x00' * 1020  # JPEG + padding
        mock_response.content = content_data
        
        # Mock iter_content to return chunks
        mock_response.iter_content.return_value = [content_data[:512], content_data[512:]]
        
        mock_get.return_value = mock_response
        
        result = api_client.partial_download('https://example.com/test.jpg', max_bytes=1024)
        
        assert result.success == True
        assert result.status_code == 206
        assert len(result.data) == 1024
        assert result.data.startswith(b'\xFF\xD8\xFF\xE0')  # JPEG signature
        
        # Check that Range header was sent
        mock_get.assert_called_once()
        call_args = mock_get.call_args
        headers = call_args[1]['headers']
        assert 'Range' in headers
        assert headers['Range'] == 'bytes=0-1023'
    
    @patch('src.api_client.APIClient.head_request')
    @patch('src.api_client.APIClient.partial_download')
    def test_verify_file_access_head_success(self, mock_partial, mock_head, api_client):
        """Test file access verification using HEAD request."""
        # Mock successful HEAD request
        mock_head.return_value = RequestResult(
            success=True,
            data=b'',
            content_type='application/pdf',
            status_code=200,
            headers={'content-length': '25000'},
            error=None,
            elapsed_time=0.5
        )
        
        result = api_client.verify_file_access(
            'https://example.com/document.pdf',
            use_head=True
        )
        
        assert result.success == True
        assert result.content_type == 'application/pdf'
        mock_head.assert_called_once()
        mock_partial.assert_not_called()  # Should not fall back to partial download
    
    @patch('src.api_client.APIClient.head_request')
    @patch('src.api_client.APIClient.partial_download')
    def test_verify_file_access_head_fallback(self, mock_partial, mock_head, api_client):
        """Test file access verification falling back to partial download."""
        # Mock HEAD request that fails with 405
        mock_head.return_value = RequestResult(
            success=False,
            data=None,
            content_type=None,
            status_code=405,
            headers={},
            error='Method not allowed',
            elapsed_time=0.1
        )
        
        # Mock successful partial download
        mock_partial.return_value = RequestResult(
            success=True,
            data=b'%PDF-1.4',
            content_type='application/pdf',
            status_code=206,
            headers={'content-length': '25000'},
            error=None,
            elapsed_time=0.8
        )
        
        result = api_client.verify_file_access(
            'https://example.com/document.pdf',
            use_head=True
        )
        
        assert result.success == True
        assert result.content_type == 'application/pdf'
        mock_head.assert_called_once()
        mock_partial.assert_called_once()  # Should fall back to partial download
    
    def test_verify_file_access_headers_usage(self, api_client):
        """Test that verify_file_access uses appropriate headers."""
        with patch('src.api_client.APIClient.head_request') as mock_head:
            mock_head.return_value = RequestResult(
                success=True, data=b'', content_type='image/jpeg',
                status_code=200, headers={}, error=None, elapsed_time=0.5
            )
            
            # Test original request
            api_client.verify_file_access('https://example.com/test.jpg', is_comparison=False)
            mock_head.assert_called_with('https://example.com/test.jpg', is_comparison=False)
            
            # Test comparison request
            api_client.verify_file_access('https://example.com/test.jpg', is_comparison=True)
            mock_head.assert_called_with('https://example.com/test.jpg', is_comparison=True) 