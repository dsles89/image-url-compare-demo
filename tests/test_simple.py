"""
Simple test to verify pytest setup works.
"""
import sys
import os

# Add src directory to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

def test_basic_functionality():
    """Test basic functionality works."""
    from url_handler import URLHandler
    
    handler = URLHandler()
    text = "Check out https://example.com/image.jpg and https://example.com/photo.png"
    urls = handler._extract_urls_from_text(text)
    
    assert len(urls) >= 1
    assert "https://example.com/image.jpg" in urls

def test_url_normalization():
    """Test URL normalization."""
    from url_handler import URLHandler
    
    handler = URLHandler()
    test_urls = ["www.example.com/image.jpg", "https://example.com/photo.png"]
    normalized = handler._normalize_urls(test_urls)
    
    # All should have proper protocols
    for url in normalized:
        assert url.startswith('http://') or url.startswith('https://'), f"URL should have protocol: {url}"

def test_curl_parsing():
    """Test CURL command parsing."""
    from curl_handler import CurlHandler
    
    handler = CurlHandler()
    curl_cmd = "curl 'https://example.com/api/endpoint'"
    parsed = handler.parse_curl_command(curl_cmd)
    
    assert parsed['url'] == 'https://example.com/api/endpoint'
    assert parsed['method'] == 'GET'

def test_curl_url_unescaping():
    """Test CURL URL unescaping."""
    from curl_handler import CurlHandler
    
    handler = CurlHandler()
    curl_cmd = "curl 'https://example.com/api?fields\\[0\\]=name&fields\\[1\\]=value'"
    parsed = handler.parse_curl_command(curl_cmd)
    
    # Should unescape the brackets
    assert 'fields[0]=name' in parsed['url']
    assert 'fields[1]=value' in parsed['url']
    assert '\\[' not in parsed['url']
    assert '\\]' not in parsed['url'] 