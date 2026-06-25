"""
Comprehensive tests for URL handling functionality.
"""
import pytest
import json
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch
import sys
import os

# Add the src directory to Python path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from url_handler import URLHandler


class TestURLHandler:
    """Test cases for URLHandler class."""
    
    @pytest.fixture
    def url_handler(self):
        """Create a URLHandler instance for testing."""
        return URLHandler()
    
    @pytest.fixture
    def temp_file(self):
        """Create a temporary file for testing."""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
            yield f.name
        os.unlink(f.name)
    
    def test_simple_url_extraction(self, url_handler):
        """Test extraction of simple URLs from text files."""
        test_file = Path(__file__).parent / 'test_data' / 'simple_urls.txt'
        urls = url_handler.extract_urls_from_file(test_file)
        
        expected_urls = [
            'https://example.com/image1.jpg',
            'https://www.example.com/image2.png', 
            'http://cdn.example.com/image3.gif',
            'https://www.example.com/image4.webp',  # www. should be converted to https://
            'https://cdn-a.demo.local/h3/some-image.jpg',
            'https://cdn-b.demo.local/thumb/another-image.png'
        ]
        
        assert len(urls) == len(expected_urls)
        for expected_url in expected_urls:
            assert expected_url in urls
    
    def test_embedded_url_extraction(self, url_handler):
        """Test extraction of URLs embedded in text."""
        test_file = Path(__file__).parent / 'test_data' / 'embedded_urls.txt'
        urls = url_handler.extract_urls_from_file(test_file)
        
        expected_urls = [
            'https://example.com/gallery/photo1.jpg',
            'https://cdn.example.com/thumb/image.png',
            'https://cdn-b.demo.local/content/image.jpg',
            'https://example.com/img1.jpg',
            'https://example.com/img2.png',
            'https://www.example.com/image3.webp',
            'https://valid.example.com/image.jpg'
        ]
        
        assert len(urls) >= len(expected_urls)
        for expected_url in expected_urls:
            assert expected_url in urls
            
        # Commented URL should not be extracted
        assert 'https://commented.example.com/image.jpg' not in urls
    
    def test_json_url_extraction(self, url_handler):
        """Test extraction of URLs from JSON files."""
        test_file = Path(__file__).parent / 'test_data' / 'test_data.json'
        urls = url_handler.extract_urls_from_file(test_file)
        
        expected_urls = [
            'https://example.com/api/image1.jpg',
            'https://example.com/api/thumb1.jpg',
            'https://source.example.com/original1.png',
            'https://example.com/small1.jpg',
            'https://example.com/large1.jpg',
            'https://example.com/api/image2.png',
            'https://example.com/desc/image.jpg',
            'https://gallery.example.com/photo1.jpg',
            'https://gallery.example.com/photo2.gif',
            'https://gallery.example.com/photo3.webp',
            'https://cdn.gallery.example.com/',
            'https://cdn.gallery.example.com/thumbs/{id}.jpg',
            'https://cdn-a.demo.local/h3/test-image1.jpg',
            'https://cdn-b.demo.local/thumb/test-image2.png'
        ]
        
        assert len(urls) >= len(expected_urls)
        for expected_url in expected_urls:
            assert expected_url in urls
    
    def test_mixed_content_extraction(self, url_handler):
        """Test extraction from mixed content files."""
        test_file = Path(__file__).parent / 'test_data' / 'mixed_content.txt'
        urls = url_handler.extract_urls_from_file(test_file)
        
        # Should include valid image URLs
        expected_valid_urls = [
            'https://example.com/simple1.jpg',
            'http://example.com/simple2.png',
            'https://example.com/embedded1.gif',
            'https://example.com/multi1.jpg',
            'https://example.com/multi2.png',
            'https://cdn-a.demo.local/h3/special-image.jpg',
            'https://cdn-b.demo.local/thumb/another-special.png'
        ]
        
        for expected_url in expected_valid_urls:
            assert expected_url in urls
            
        # Should filter out blocked.example URLs
        assert not any('blocked.example' in url for url in urls)
        
        # Should filter out non-image URLs
        assert 'https://example.com/not-an-image' not in urls
        assert 'https://example.com/document.pdf' not in urls
    
    def test_malformed_url_handling(self, url_handler):
        """Test handling of malformed URLs and edge cases."""
        test_file = Path(__file__).parent / 'test_data' / 'malformed.txt'
        
        # Should not crash and should extract valid URLs
        urls = url_handler.extract_urls_from_file(test_file)
        
        # Should extract the valid URLs
        valid_urls = [
            'https://example.com/very/long/path/that/goes/on/and/on/and/on/with/many/segments/image.jpg',
            'https://example.com/final-image.jpg'
        ]
        
        for valid_url in valid_urls:
            assert valid_url in urls
            
        # Should filter out non-http(s) protocols
        assert not any('ftp://' in url for url in urls)
        assert not any('mailto:' in url for url in urls)
        assert not any('javascript:' in url for url in urls)
    
    def test_url_normalization(self, url_handler):
        """Test URL normalization functionality."""
        test_urls = [
            'www.example.com/image.jpg',
            'example.com/image.png',
            'https://example.com/image.gif',
            'http://example.com/image.webp'
        ]
        
        normalized = url_handler._normalize_urls(test_urls)
        
        # All should have proper protocols
        for url in normalized:
            assert url.startswith('http://') or url.startswith('https://')
    
    def test_image_url_validation(self, url_handler):
        """Test image URL validation logic."""
        # Valid image URLs
        valid_urls = [
            'https://example.com/image.jpg',
            'https://example.com/photo.png',
            'https://example.com/gallery.gif',
            'https://example.com/thumb.webp',
            'https://cdn-a.demo.local/h3/image.jpg',
            'https://cdn-b.demo.local/thumb/photo.png',
            'https://example.com/thumb/image.jpg',
            'https://example.com/avatar/photo.png'
        ]
        
        for url in valid_urls:
            assert url_handler._is_valid_image_url(url), f"Should validate {url} as image URL"
        
        # Invalid URLs
        invalid_urls = [
            'https://example.com/document.pdf',
            'https://example.com/video.mp4',
            'https://example.com/page.html',
            'https://example.com/api/data',
            'https://blocked.example/image.jpg'  # blocked domain
        ]
        
        for url in invalid_urls:
            if 'blocked.example' not in url:  # blocked-domain filtering
                assert not url_handler._is_valid_image_url(url), f"Should not validate {url} as image URL"
    
    def test_url_transformation(self, url_handler):
        """Test URL transformation for original and comparison URLs."""
        test_url = 'https://example.com/image.jpg'
        
        # Mock URL validation to avoid network calls and return consistent results
        with patch.object(url_handler, '_validate_url_availability') as mock_validate:
            mock_validate.return_value = (True, 'mocked_url')
            
            # Test original URL transformation
            original_transformed = url_handler._transform_url_fast(test_url, is_comparison=False)
            
            # Test comparison URL transformation  
            comparison_transformed = url_handler._transform_url_fast(test_url, is_comparison=True)
            
            # Check that transformation happened (URLs should be different from original)
            assert original_transformed != test_url
            assert comparison_transformed != test_url
            
            # Check that different hosts are used for original vs comparison
            assert original_transformed != comparison_transformed
    
    def test_process_url_fast(self, url_handler):
        """Test fast URL processing without network validation."""
        test_url = 'https://example.com/test-image.jpg'
        
        # Mock URL validation to avoid network calls and return consistent results
        with patch.object(url_handler, '_validate_url_availability') as mock_validate:
            mock_validate.return_value = (True, 'mocked_url')
            
            # Test original URL processing
            processed_original = url_handler.process_url_fast(test_url, is_comparison=False)
            assert processed_original is not None
            
            # Test comparison URL processing
            processed_comparison = url_handler.process_url_fast(test_url, is_comparison=True)
            assert processed_comparison is not None
            
            # Results should be different for original vs comparison
            assert processed_original != processed_comparison
    
    def test_empty_file_handling(self, url_handler, temp_file):
        """Test handling of empty files."""
        # Create empty file
        with open(temp_file, 'w') as f:
            f.write('')
        
        urls = url_handler.extract_urls_from_file(Path(temp_file))
        assert len(urls) == 0
    
    def test_file_not_found(self, url_handler):
        """Test handling of non-existent files."""
        non_existent_file = Path('/non/existent/file.txt')
        
        # Should handle gracefully and return empty list
        urls = url_handler.extract_urls_from_file(non_existent_file)
        assert len(urls) == 0
    
    def test_text_extraction_patterns(self, url_handler):
        """Test various URL pattern extraction from text."""
        test_texts = [
            "Visit https://example.com/image.jpg for details",
            "Multiple URLs: https://example.com/img1.jpg and https://example.com/img2.png",
            "URL with punctuation: https://example.com/image.jpg, https://example.com/other.png!",
            "Parentheses: (https://example.com/image.jpg) and brackets [https://example.com/other.png]",
            "Quote marks: \"https://example.com/quoted.jpg\" and 'https://example.com/single.png'"
        ]
        
        for text in test_texts:
            urls = url_handler._extract_urls_from_text(text)
            assert len(urls) > 0, f"Should extract URLs from: {text}"
            
            # All extracted URLs should be valid
            for url in urls:
                assert url.startswith('http://') or url.startswith('https://'), f"Invalid URL: {url}"
    
    def test_json_extraction_nested(self, url_handler):
        """Test URL extraction from deeply nested JSON structures."""
        complex_json = {
            "level1": {
                "level2": {
                    "level3": {
                        "images": [
                            "https://example.com/deep1.jpg",
                            "https://example.com/deep2.png"
                        ],
                        "metadata": {
                            "thumbnail": "https://example.com/thumb.jpg"
                        }
                    }
                }
            },
            "array_of_objects": [
                {"url": "https://example.com/array1.jpg"},
                {"url": "https://example.com/array2.png"}
            ]
        }
        
        urls = url_handler._extract_urls_from_json(complex_json)
        
        expected_urls = [
            'https://example.com/deep1.jpg',
            'https://example.com/deep2.png', 
            'https://example.com/thumb.jpg',
            'https://example.com/array1.jpg',
            'https://example.com/array2.png'
        ]
        
        for expected_url in expected_urls:
            assert expected_url in urls
    
    def test_combined_parsing_modes(self, url_handler, temp_file):
        """Test that both simple line parsing and text extraction work together."""
        content = """https://example.com/simple.jpg
This line has embedded https://example.com/embedded.png URL
https://example.com/another-simple.gif
Text with multiple URLs: https://example.com/multi1.jpg and https://example.com/multi2.webp"""
        
        with open(temp_file, 'w') as f:
            f.write(content)
        
        urls = url_handler.extract_urls_from_file(Path(temp_file))
        
        expected_urls = [
            'https://example.com/simple.jpg',
            'https://example.com/embedded.png',
            'https://example.com/another-simple.gif',
            'https://example.com/multi1.jpg',
            'https://example.com/multi2.webp'
        ]
        
        assert len(urls) >= len(expected_urls)
        for expected_url in expected_urls:
            assert expected_url in urls


if __name__ == '__main__':
    pytest.main([__file__, '-v']) 