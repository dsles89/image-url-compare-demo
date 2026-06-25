"""
Tests for separate headers functionality.
"""
import pytest
from unittest.mock import Mock, patch, MagicMock
from pathlib import Path

from src.api_client import APIClient
from src.url_handler import URLHandler
from config.settings import CONFIG


class TestSeparateHeaders:
    """Test separate headers functionality for original vs comparison requests."""
    
    @pytest.fixture
    def base_config(self):
        """Base configuration for testing."""
        return {
            'request': {
                'timeout': 30,
                'max_retries': 3,
                'webp_enabled': True,
                'invalidate_cache': True,
                'verify_ssl': False,
                'original_cloud_domain': 'origin.demo-cdn.local',
                'comparison': {
                    'host': 'processor.demo-cdn.local',
                    'headers': {
                        'x-demo-channel': 'baseline'
                    }
                }
            },
            'headers': {
                'webp_accept': {'Accept': 'image/webp,image/*;q=0.8,*/*;q=0.5'},
                'jpeg_accept': {'Accept': 'image/jpeg,image/*;q=0.8,*/*;q=0.5'},
                'modified_headers': {},
                'original_headers': {},
                'comparison_headers': {}
            }
        }
    
    @pytest.fixture
    def api_client(self, base_config):
        """Create APIClient instance with test configuration."""
        return APIClient(base_config)
    
    def test_original_headers_only(self, api_client):
        """Test that original-specific headers are only added to original requests."""
        # Add original-specific headers
        api_client.headers['original_headers'] = {'X-Original-Header': 'original-value'}
        
        # Test original request headers
        original_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=False)
        assert 'X-Original-Header' in original_headers
        assert original_headers['X-Original-Header'] == 'original-value'
        
        # Test comparison request headers (should not include original headers)
        comparison_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=True)
        assert 'X-Original-Header' not in comparison_headers
    
    def test_comparison_headers_only(self, api_client):
        """Test that comparison-specific headers are only added to comparison requests."""
        # Add comparison-specific headers
        api_client.headers['comparison_headers'] = {'X-Comparison-Header': 'comparison-value'}
        
        # Test original request headers (should not include comparison headers)
        original_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=False)
        assert 'X-Comparison-Header' not in original_headers
        
        # Test comparison request headers
        comparison_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=True)
        assert 'X-Comparison-Header' in comparison_headers
        assert comparison_headers['X-Comparison-Header'] == 'comparison-value'
    
    def test_modified_headers_in_both(self, api_client):
        """Test that modified headers are added to both original and comparison requests."""
        # Add modified headers (common to both)
        api_client.headers['modified_headers'] = {'X-Common-Header': 'common-value'}
        
        # Test original request headers
        original_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=False)
        assert 'X-Common-Header' in original_headers
        assert original_headers['X-Common-Header'] == 'common-value'
        
        # Test comparison request headers
        comparison_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=True)
        assert 'X-Common-Header' in comparison_headers
        assert comparison_headers['X-Common-Header'] == 'common-value'
    
    def test_cloud_channel_header_in_comparison(self, api_client):
        """Test that cloud-channel header is included in comparison requests."""
        # Test comparison request headers
        comparison_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=True)
        assert 'x-demo-channel' in comparison_headers
        assert comparison_headers['x-demo-channel'] == 'baseline'
        
        # Test original request headers (should not include cloud-channel)
        original_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=False)
        assert 'x-demo-channel' not in original_headers
    
    def test_combined_headers_scenario(self, api_client):
        """Test complex scenario with all types of headers."""
        # Set up all types of headers
        api_client.headers['modified_headers'] = {'X-Common': 'common-value'}
        api_client.headers['original_headers'] = {'X-Original': 'original-value'}
        api_client.headers['comparison_headers'] = {'X-Comparison': 'comparison-value'}
        
        # Test original request headers
        original_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=False)
        assert 'X-Common' in original_headers
        assert 'X-Original' in original_headers
        assert 'X-Comparison' not in original_headers
        assert 'x-demo-channel' not in original_headers
        
        # Test comparison request headers
        comparison_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=True)
        assert 'X-Common' in comparison_headers
        assert 'X-Original' not in comparison_headers
        assert 'X-Comparison' in comparison_headers
        assert 'x-demo-channel' in comparison_headers
    
    def test_webp_headers_original(self, api_client):
        """Test WebP headers in original requests."""
        headers = api_client._get_headers('https://example.com/test.jpg', use_webp=True, is_comparison=False)
        assert 'Accept' in headers
        assert 'image/webp' in headers['Accept']
    
    def test_webp_headers_comparison(self, api_client):
        """Test WebP headers in comparison requests."""
        headers = api_client._get_headers('https://example.com/test.jpg', use_webp=True, is_comparison=True)
        assert 'Accept' in headers
        assert 'image/webp' in headers['Accept']
    
    def test_cache_control_headers(self, api_client):
        """Test cache control headers are added when invalidate_cache is enabled."""
        # Test both original and comparison requests
        for is_comparison in [False, True]:
            headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=is_comparison)
            assert 'Cache-Control' in headers
            assert headers['Cache-Control'] == 'no-cache'
            assert 'Pragma' in headers
            assert headers['Pragma'] == 'no-cache'
    
    def test_header_precedence(self, api_client):
        """Test header precedence when same header key is defined in multiple places."""
        # Set up conflicting headers
        api_client.headers['modified_headers'] = {'X-Test': 'common-value'}
        api_client.headers['original_headers'] = {'X-Test': 'original-value'}
        api_client.headers['comparison_headers'] = {'X-Test': 'comparison-value'}
        
        # Original request should use original-specific value
        original_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=False)
        assert original_headers['X-Test'] == 'original-value'  # Original headers should override common
        
        # Comparison request should use comparison-specific value
        comparison_headers = api_client._get_headers('https://example.com/test.jpg', is_comparison=True)
        assert comparison_headers['X-Test'] == 'comparison-value'  # Comparison headers should override common


class TestHeadersConfiguration:
    """Test header configuration parsing from command line arguments."""
    
    def test_parse_header_argument(self):
        """Test parsing of header arguments in the format KEY:VALUE."""
        from src.main import update_config
        from argparse import Namespace
        
        # Mock args with header configurations
        args = Namespace(
            header=['Content-Type:application/json', 'User-Agent:TestAgent'],
            header_original=['X-Original:original-value'],
            header_comparison=['X-Comparison:comparison-value', 'neworigin:1'],
            original_host=None,
            comparison_host=None,
            cloud_channel=None,
            threshold=None,
            tolerance=None,
            verify_files=False,
            auto_mode=False,
            max_download_size=1024,
            use_head_requests=False,
            content_type_filter=None,
            image_extensions='jpg,png,gif',
            no_webp=False,
            no_cache=False
        )
        
        config = update_config(args)
        
        # Check common headers
        assert 'Content-Type' in config['headers']['modified_headers']
        assert config['headers']['modified_headers']['Content-Type'] == 'application/json'
        assert 'User-Agent' in config['headers']['modified_headers']
        assert config['headers']['modified_headers']['User-Agent'] == 'TestAgent'
        
        # Check original-specific headers
        assert 'X-Original' in config['headers']['original_headers']
        assert config['headers']['original_headers']['X-Original'] == 'original-value'
        
        # Check comparison-specific headers
        assert 'X-Comparison' in config['headers']['comparison_headers']
        assert config['headers']['comparison_headers']['X-Comparison'] == 'comparison-value'
        assert 'neworigin' in config['headers']['comparison_headers']
        assert config['headers']['comparison_headers']['neworigin'] == '1'
    
    def test_malformed_header_arguments(self):
        """Test handling of malformed header arguments."""
        from src.main import update_config
        from argparse import Namespace
        
        # Mock args with malformed headers
        args = Namespace(
            header=['ValidHeader:value', 'InvalidHeaderNoColon'],
            header_original=['ValidOriginal:value', 'InvalidOriginal'],
            header_comparison=['ValidComparison:value', 'InvalidComparison'],
            original_host=None,
            comparison_host=None,
            cloud_channel=None,
            threshold=None,
            tolerance=None,
            verify_files=False,
            auto_mode=False,
            max_download_size=1024,
            use_head_requests=False,
            content_type_filter=None,
            image_extensions='jpg,png,gif',
            no_webp=False,
            no_cache=False
        )
        
        config = update_config(args)
        
        # Should only include valid headers, ignore malformed ones
        assert 'ValidHeader' in config['headers']['modified_headers']
        assert 'InvalidHeaderNoColon' not in config['headers']['modified_headers']
        
        assert 'ValidOriginal' in config['headers']['original_headers']
        assert 'InvalidOriginal' not in config['headers']['original_headers']
        
        assert 'ValidComparison' in config['headers']['comparison_headers']
        assert 'InvalidComparison' not in config['headers']['comparison_headers']
    
    def test_header_whitespace_handling(self):
        """Test that header parsing handles whitespace correctly."""
        from src.main import update_config
        from argparse import Namespace
        
        # Mock args with headers containing whitespace
        args = Namespace(
            header=['  Spaced-Header  :  spaced value  '],
            header_original=None,
            header_comparison=None,
            original_host=None,
            comparison_host=None,
            cloud_channel=None,
            threshold=None,
            tolerance=None,
            verify_files=False,
            auto_mode=False,
            max_download_size=1024,
            use_head_requests=False,
            content_type_filter=None,
            image_extensions='jpg,png,gif',
            no_webp=False,
            no_cache=False
        )
        
        config = update_config(args)
        
        # Should trim whitespace from both key and value
        assert 'Spaced-Header' in config['headers']['modified_headers']
        assert config['headers']['modified_headers']['Spaced-Header'] == 'spaced value' 