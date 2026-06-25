"""
Tests for host configuration and URL transformation logic.
"""
import pytest
from unittest.mock import Mock, patch
from argparse import Namespace

from src.main import update_config
from src.url_handler import URLHandler
from config.settings import CONFIG


class TestHostConfiguration:
    """Test the simplified host configuration logic."""
    
    def test_original_host_enables_transformation(self):
        """Test that specifying --original-host automatically enables URL transformation."""
        args = Namespace(
            original_host='my-custom-host.com',
            comparison_host=None,
            cloud_channel=None,
            header=None,
            header_original=None,
            header_comparison=None,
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
        
        # Should automatically enable URL transformation
        assert config['request']['request_cloud_urls'] == True
        assert config['request']['original_cloud_domain'] == 'my-custom-host.com'
    
    def test_no_comparison_host_uses_original_hosts(self):
        """Test that no comparison host means using original hosts from URLs."""
        args = Namespace(
            original_host='custom-original.com',
            comparison_host=None,  # No comparison host specified
            cloud_channel=None,
            header=None,
            header_original=None,
            header_comparison=None,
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
        
        # Comparison host should be None (use original hosts)
        assert config['request']['comparison']['host'] is None
    
    def test_comparison_host_specified(self):
        """Test behavior when comparison host is explicitly specified."""
        args = Namespace(
            original_host='original-host.com',
            comparison_host='comparison-host.com',
            cloud_channel=None,
            header=None,
            header_original=None,
            header_comparison=None,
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
        
        # Should use the specified comparison host
        assert config['request']['comparison']['host'] == 'comparison-host.com'
    
    def test_comparison_headers_warning_no_comparison_host(self):
        """Test warning when comparison headers are set but no comparison host is specified."""
        args = Namespace(
            original_host='original-host.com',
            comparison_host=None,  # No comparison host
            cloud_channel='test-channel',  # But comparison-specific header is set
            header=None,
            header_original=None,
            header_comparison=['neworigin:1'],  # And comparison-specific header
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
        
        # Should not raise an error, but would log a warning
        config = update_config(args)
        
        # Headers should still be configured
        assert config['request']['comparison']['headers']['cloud-channel'] == 'test-channel'
        assert 'neworigin' in config['headers']['comparison_headers']


class TestURLTransformation:
    """Test URL transformation logic in URLHandler."""
    
    @pytest.fixture
    def url_handler_original_only(self):
        """URLHandler configured for original URL transformation only."""
        config = {
            'request': {
                'request_cloud_urls': True,
                'original_cloud_domain': 'custom-original.com',
                'comparison': {
                    'host': None  # No comparison host - use original hosts
                }
            }
        }
        return URLHandler(config)
    
    @pytest.fixture
    def url_handler_both_hosts(self):
        """URLHandler configured with both original and comparison hosts."""
        config = {
            'request': {
                'request_cloud_urls': True,
                'original_cloud_domain': 'custom-original.com',
                'comparison': {
                    'host': 'custom-comparison.com'
                }
            }
        }
        return URLHandler(config)
    
    def test_original_url_transformation(self, url_handler_original_only):
        """Test transformation of original URLs."""
        with patch.object(url_handler_original_only, '_validate_url_availability', return_value=(True, 'https://custom-original.com/path/image.jpg')):
            transformed = url_handler_original_only._transform_url(
                'https://example.com/path/image.jpg', 
                is_comparison=False
            )
            assert 'custom-original.com' in transformed
    
    def test_comparison_url_no_host_uses_original(self, url_handler_original_only):
        """Test that comparison URLs use original host when no comparison host is set."""
        # When comparison_host is None, should return original URL unchanged
        original_url = 'https://example.com/path/image.jpg'
        transformed = url_handler_original_only._transform_url(
            original_url, 
            is_comparison=True
        )
        assert transformed == original_url  # Should return unchanged
    
    def test_comparison_url_with_host(self, url_handler_both_hosts):
        """Test that comparison URLs use comparison host when specified."""
        with patch.object(url_handler_both_hosts, '_validate_url_availability', return_value=(True, 'https://custom-comparison.com/path/image.jpg')):
            transformed = url_handler_both_hosts._transform_url(
                'https://example.com/path/image.jpg', 
                is_comparison=True
            )
            assert 'custom-comparison.com' in transformed
    
    def test_no_transformation_when_disabled(self):
        """Test that URLs are not transformed when transformation is disabled."""
        config = {
            'request': {
                'request_cloud_urls': False,
                'original_cloud_domain': 'custom-original.com',
                'comparison': {
                    'host': None  # Set to None to disable comparison transformation too
                }
            }
        }
        url_handler = URLHandler(config)
        
        original_url = 'https://example.com/path/image.jpg'
        
        # Both original and comparison should return unchanged when transformation is disabled
        original_result = url_handler._transform_url(original_url, is_comparison=False)
        comparison_result = url_handler._transform_url(original_url, is_comparison=True)
        
        assert original_result == original_url
        assert comparison_result == original_url


class TestHostConfigurationEdgeCases:
    """Test edge cases in host configuration."""
    
    def test_malformed_host_handling(self):
        """Test handling of malformed host specifications."""
        args = Namespace(
            original_host='',  # Empty host
            comparison_host='   ',  # Whitespace-only host
            cloud_channel=None,
            header=None,
            header_original=None,
            header_comparison=None,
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
        
        # Empty/whitespace hosts should be handled gracefully
        # (specifics depend on implementation, but shouldn't crash)
        assert 'original_cloud_domain' in config['request']
        assert 'comparison' in config['request']
    
    def test_protocol_handling_in_hosts(self):
        """Test that protocol prefixes in hosts are handled correctly."""
        args = Namespace(
            original_host='https://custom-original.com',  # With protocol
            comparison_host='http://custom-comparison.com',  # With different protocol
            cloud_channel=None,
            header=None,
            header_original=None,
            header_comparison=None,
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
        
        # Configuration should handle protocol prefixes appropriately
        # (implementation detail - might strip protocols or handle them)
        assert config['request']['original_cloud_domain'] is not None
        assert config['request']['comparison']['host'] is not None 