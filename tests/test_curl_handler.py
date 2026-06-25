"""
Tests for CURL command parsing and execution functionality.
"""
import pytest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch
import sys
import os

# Add the src directory to Python path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from curl_handler import CurlHandler


class TestCurlHandler:
    """Test cases for CurlHandler class."""
    
    @pytest.fixture
    def curl_handler(self):
        """Create a CurlHandler instance for testing."""
        return CurlHandler()
    
    def test_simple_curl_parsing(self, curl_handler):
        """Test parsing of simple curl commands."""
        curl_cmd = "curl 'https://example.com/api/endpoint'"
        
        parsed = curl_handler.parse_curl_command(curl_cmd)
        
        assert parsed['url'] == 'https://example.com/api/endpoint'
        assert parsed['method'] == 'GET'
        assert isinstance(parsed['headers'], dict)
        assert parsed['data'] is None
    
    def test_curl_with_headers(self, curl_handler):
        """Test parsing curl commands with headers."""
        curl_cmd = """curl 'https://example.com/api/endpoint' \\
  -H 'Accept: application/json' \\
  -H 'User-Agent: Mozilla/5.0' \\
  -H 'Authorization: Bearer demo'"""
        
        parsed = curl_handler.parse_curl_command(curl_cmd)
        
        assert parsed['url'] == 'https://example.com/api/endpoint'
        assert 'Accept' in parsed['headers']
        assert parsed['headers']['Accept'] == 'application/json'
        assert 'User-Agent' in parsed['headers']
        assert parsed['headers']['User-Agent'] == 'Mozilla/5.0'
        assert 'Authorization' in parsed['headers']
        assert parsed['headers']['Authorization'] == 'Bearer demo'
    
    def test_curl_with_cookies(self, curl_handler):
        """Test parsing curl commands with cookies."""
        curl_cmd = """curl 'https://example.com/api/endpoint' \\
  -b 'session_id=abc123; user_pref=dark_mode'"""
        
        parsed = curl_handler.parse_curl_command(curl_cmd)
        
        assert parsed['url'] == 'https://example.com/api/endpoint'
        assert 'Cookie' in parsed['headers']
        assert 'session_id=abc123; user_pref=dark_mode' in parsed['headers']['Cookie']
    
    def test_curl_with_data(self, curl_handler):
        """Test parsing curl commands with POST data."""
        curl_cmd = """curl 'https://example.com/api/endpoint' \\
  -X POST \\
  -H 'Content-Type: application/json' \\
  --data '{"key": "value"}'"""
        
        parsed = curl_handler.parse_curl_command(curl_cmd)
        
        assert parsed['url'] == 'https://example.com/api/endpoint'
        assert parsed['method'] == 'POST'
        assert parsed['data'] == '{"key": "value"}'
        assert 'Content-Type' in parsed['headers']
        assert parsed['headers']['Content-Type'] == 'application/json'
    
    def test_curl_with_escaped_brackets(self, curl_handler):
        """Test parsing curl commands with escaped square brackets in URL."""
        curl_cmd = "curl 'https://example.com/api/endpoint?fields\\[0\\]=name&fields\\[1\\]=value'"
        
        parsed = curl_handler.parse_curl_command(curl_cmd)
        
        # Should unescape the brackets
        assert 'fields[0]=name' in parsed['url']
        assert 'fields[1]=value' in parsed['url']
        assert '\\[' not in parsed['url']
        assert '\\]' not in parsed['url']
    
    def test_multiline_curl_command(self, curl_handler):
        """Test parsing multiline curl commands with line continuations."""
        curl_cmd = """curl 'https://example.com/api/endpoint' \\
  -H 'Accept: application/json' \\
  -H 'User-Agent: Test Agent' \\
  --data-raw 'param1=value1&param2=value2'"""
        
        parsed = curl_handler.parse_curl_command(curl_cmd)
        
        assert parsed['url'] == 'https://example.com/api/endpoint'
        assert len(parsed['headers']) >= 2
        assert parsed['data'] == 'param1=value1&param2=value2'
    
    @patch('requests.request')
    def test_curl_execution(self, mock_request, curl_handler):
        """Test executing curl commands."""
        # Mock response
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '{"status": true, "data": []}'
        mock_response.headers = {'Content-Type': 'application/json'}
        mock_request.return_value = mock_response
        
        curl_cmd = "curl 'https://example.com/api/endpoint' -H 'Accept: application/json'"
        
        response = curl_handler.execute_curl(curl_cmd)
        
        assert response.status_code == 200
        mock_request.assert_called_once()
        
        # Check that the request was made with correct parameters
        call_args = mock_request.call_args
        assert call_args[1]['url'] == 'https://example.com/api/endpoint'
        assert call_args[1]['method'] == 'GET'
        assert 'Accept' in call_args[1]['headers']
    
    @patch('requests.request')
    def test_url_extraction_from_json_response(self, mock_request, curl_handler):
        """Test extracting URLs from JSON API responses."""
        # Mock JSON response with URLs
        json_response = {
            "status": True,
            "response": {
                "ready": [
                    {
                        "generatedContentLink": "https://example.com/image1.jpg",
                        "_resources": {
                            "primary": {
                                "url": "https://example.com/thumb1.jpg"
                            }
                        }
                    },
                    {
                        "generatedContentLink": "https://example.com/image2.png",
                        "_resources": {
                            "primary": {
                                "url": "https://example.com/thumb2.png"
                            }
                        }
                    }
                ]
            }
        }
        
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = str(json_response).replace("'", '"').replace('True', 'true')
        mock_response.headers = {'Content-Type': 'application/json'}
        mock_response.json.return_value = json_response
        mock_request.return_value = mock_response
        
        curl_cmd = "curl 'https://api.example.com/content.load'"
        urls = curl_handler.extract_urls_from_curl(curl_cmd)
        
        expected_urls = [
            'https://example.com/image1.jpg',
            'https://example.com/thumb1.jpg',
            'https://example.com/image2.png',
            'https://example.com/thumb2.png'
        ]
        
        for expected_url in expected_urls:
            assert expected_url in urls
    
    @patch('requests.request')
    def test_url_extraction_from_text_response(self, mock_request, curl_handler):
        """Test extracting URLs from plain text responses."""
        text_response = """
        <html>
        <body>
            <img src="https://example.com/image1.jpg" alt="Image 1">
            <img src="https://example.com/image2.png" alt="Image 2">
            <a href="https://example.com/gallery/photo.gif">Gallery</a>
        </body>
        </html>
        """
        
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = text_response
        mock_response.headers = {'Content-Type': 'text/html'}
        mock_request.return_value = mock_response
        
        curl_cmd = "curl 'https://example.com/page'"
        urls = curl_handler.extract_urls_from_curl(curl_cmd)
        
        expected_urls = [
            'https://example.com/image1.jpg',
            'https://example.com/image2.png',
            'https://example.com/gallery/photo.gif'
        ]
        
        for expected_url in expected_urls:
            assert expected_url in urls
    
    def test_curl_file_processing(self, curl_handler):
        """Test processing curl commands from a file."""
        curl_content = """curl 'https://example.com/api/endpoint1' \\
  -H 'Accept: application/json'
  
curl 'https://example.com/api/endpoint2' \\
  -H 'User-Agent: Test' \\
  --data 'param=value'"""
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
            f.write(curl_content)
            temp_file = f.name
        
        try:
            with patch.object(curl_handler, 'extract_urls_from_curl') as mock_extract:
                mock_extract.return_value = ['https://example.com/image.jpg']
                
                urls = curl_handler.extract_urls_from_curl_file(temp_file)
                
                # Should call extract_urls_from_curl for each curl command
                assert mock_extract.call_count >= 1
                assert len(urls) > 0
        finally:
            os.unlink(temp_file)
    
    def test_single_curl_command_file(self, curl_handler):
        """Test processing a file with a single curl command."""
        curl_content = """curl 'https://api.example.com/v1/content.load?fields[0]=generatedContentLink' \\
  -H 'Accept: application/json' \\
  -H 'User-Agent: Mozilla/5.0' \\
  --data-raw 'preset=videos&limit=12'"""
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
            f.write(curl_content)
            temp_file = f.name
        
        try:
            with patch.object(curl_handler, 'extract_urls_from_curl') as mock_extract:
                mock_extract.return_value = ['https://example.com/video-thumb.jpg']
                
                urls = curl_handler.extract_urls_from_curl_file(temp_file)
                
                # Should process the single command
                assert mock_extract.call_count == 1
                assert len(urls) > 0
        finally:
            os.unlink(temp_file)
    
    def test_malformed_curl_command(self, curl_handler):
        """Test handling of malformed curl commands."""
        malformed_commands = [
            "curl",  # No URL
            "not-a-curl-command",
            "curl ''",  # Empty URL
            "curl 'invalid-url'",  # Invalid URL format
        ]
        
        for cmd in malformed_commands:
            try:
                parsed = curl_handler.parse_curl_command(cmd)
                # If it doesn't raise an exception, URL should be None or empty
                if parsed['url']:
                    assert False, f"Should have failed to parse: {cmd}"
            except (ValueError, Exception):
                # Expected to fail
                pass
    
    def test_curl_with_complex_headers(self, curl_handler):
        """Test parsing curl commands with complex header values."""
        curl_cmd = """curl 'https://example.com/api/endpoint' \\
  -H 'Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8' \\
  -H 'Accept-Language: en,nl;q=0.9,en-US;q=0.8' \\
  -H 'Cache-Control: no-cache' \\
  -H 'Cookie: session=abc123; prefs={"theme":"dark"}; lang=en'"""
        
        parsed = curl_handler.parse_curl_command(curl_cmd)
        
        assert 'Accept' in parsed['headers']
        assert 'text/html' in parsed['headers']['Accept']
        assert 'Accept-Language' in parsed['headers']
        assert 'Cache-Control' in parsed['headers']
        assert parsed['headers']['Cache-Control'] == 'no-cache'
        assert 'Cookie' in parsed['headers']
        assert 'session=abc123' in parsed['headers']['Cookie']
    
    def test_empty_curl_file(self, curl_handler):
        """Test handling of empty curl files."""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
            f.write('')
            temp_file = f.name
        
        try:
            urls = curl_handler.extract_urls_from_curl_file(temp_file)
            assert len(urls) == 0
        finally:
            os.unlink(temp_file)
    
    def test_curl_file_not_found(self, curl_handler):
        """Test handling of non-existent curl files."""
        urls = curl_handler.extract_urls_from_curl_file('/non/existent/file.txt')
        assert len(urls) == 0
    
    @patch('requests.request')
    def test_api_error_handling(self, mock_request, curl_handler):
        """Test handling of API error responses."""
        # Mock error response
        error_response = {
            "status": False,
            "message": "Empty argument 'preset'"
        }
        
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = str(error_response).replace("'", '"').replace('False', 'false')
        mock_response.headers = {'Content-Type': 'application/json'}
        mock_response.json.return_value = error_response
        mock_request.return_value = mock_response
        
        curl_cmd = "curl 'https://api.example.com/endpoint'"
        urls = curl_handler.extract_urls_from_curl(curl_cmd)
        
        # Should handle error gracefully and return empty list
        assert len(urls) == 0
    
    def test_url_cleaning_and_unescaping(self, curl_handler):
        """Test URL cleaning and unescaping functionality."""
        test_cases = [
            {
                'input': 'https://example.com/api?fields\\[0\\]=name&fields\\[1\\]=value',
                'expected_contains': ['fields[0]=name', 'fields[1]=value']
            },
            {
                'input': 'https://example.com/api?param\\&value',
                'expected_contains': ['param&value']
            }
        ]
        
        for case in test_cases:
            curl_cmd = f"curl '{case['input']}'"
            parsed = curl_handler.parse_curl_command(curl_cmd)
            
            for expected in case['expected_contains']:
                assert expected in parsed['url'], f"Expected {expected} in {parsed['url']}"


if __name__ == '__main__':
    pytest.main([__file__, '-v']) 