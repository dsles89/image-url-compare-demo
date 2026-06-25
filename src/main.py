"""
Main module for image comparison tool.
"""
import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any, Set, Tuple, Generator
import io
import base64
from PIL import Image
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
from queue import Queue
import json
import time
import re
from urllib.parse import urlparse, unquote

from config.settings import CONFIG
from src.logger import setup_logger, logger
from src.url_handler import URLHandler
from src.api_client import APIClient, RequestResult, append_params_to_url
from src.image_processor import ImageProcessor, ComparisonResult
from src.report_generator import ReportGenerator, ImageComparison
from src.error_tracker import ErrorTracker
from src.curl_handler import CurlHandler
from src.file_verifier import FileAccessChecker, ProcessingMode, FileAccessResult

def parse_args() -> argparse.Namespace:
    """
    Parse command line arguments.
    
    Returns:
        Parsed arguments
    """
    parser = argparse.ArgumentParser(
        description="Compare images from URLs with their cloud versions"
    )
    
    # Input options
    input_group = parser.add_mutually_exclusive_group(required=True)
    input_group.add_argument(
        '-u', '--urls',
        nargs='+',
        help='List of image URLs to compare'
    )
    input_group.add_argument(
        '-f', '--file',
        type=Path,
        help='File containing image URLs (one per line)'
    )
    input_group.add_argument(
        '--run-problematic',
        action='store_true',
        help='Run all problematic URLs (except those marked to skip)'
    )
    input_group.add_argument(
        '--curl',
        type=str,
        help='CURL command to execute and extract image URLs'
    )
    input_group.add_argument(
        '--curl-file',
        type=Path,
        help='File containing CURL commands to execute and extract image URLs'
    )
    
    # Output options
    parser.add_argument(
        '-o', '--output',
        type=Path,
        default=Path('reports'),
        help='Output directory for reports (default: reports)'
    )
    
    # URL transformation options
    url_group = parser.add_argument_group('URL Transformation Options')
    url_group.add_argument(
        '--original-host',
        help='Host to use for original URLs (enables URL transformation; if not specified, original URLs are used as-is)'
    )
    url_group.add_argument(
        '--comparison-host',
        help='Host to use for comparison URLs (if not specified, uses original hosts from URLs as-is)'
    )
    url_group.add_argument(
        '--cloud-channel',
        help='Value for cloud-channel header in comparison requests (default: current)'
    )
    url_group.add_argument(
        '--header',
        action='append',
        metavar='KEY:VALUE',
        help='Add custom header as key:value pair to BOTH original and comparison requests (can be used multiple times)'
    )
    url_group.add_argument(
        '--header-original',
        action='append',
        metavar='KEY:VALUE',
        help='Add custom header as key:value pair to ORIGINAL requests only (can be used multiple times)'
    )
    url_group.add_argument(
        '--header-comparison',
        action='append',
        metavar='KEY:VALUE',
        help='Add custom header as key:value pair to COMPARISON requests only (can be used multiple times)'
    )
    url_group.add_argument(
        '--append-param',
        action='append',
        metavar='KEY=VALUE',
        help='Append arbitrary key=value as query param to all image URLs (can be used multiple times)'
    )
    url_group.add_argument(
        '--force-protocol',
        choices=['http', 'https'],
        help='Force specific protocol for all URLs (if not specified, defaults to HTTPS with HTTP fallback)'
    )
    
    # Comparison options
    parser.add_argument(
        '--threshold',
        type=float,
        help='Similarity threshold (0-100), lower than this value means images are considered different (default: 98.0% similarity)'
    )
    parser.add_argument(
        '--tolerance',
        type=float,
        help='Pixel by pixel comparison tolerance (0-100), default 5px diff tolerance, affects the similarity calculation'
    )
    
    # File verification options
    file_group = parser.add_argument_group('File Verification Options')
    file_group.add_argument(
        '--verify-files',
        action='store_true',
        help='Enable file verification mode (check accessibility without downloading full content)'
    )
    file_group.add_argument(
        '--max-download-size',
        type=int,
        default=1024,
        metavar='BYTES',
        help='Maximum bytes to download for file verification (default: 1024)'
    )
    file_group.add_argument(
        '--use-head-requests',
        action='store_true',
        help='Prefer HEAD requests over partial GET for file verification'
    )
    file_group.add_argument(
        '--content-type-filter',
        action='append',
        metavar='TYPE',
        help='Only verify files with specific content types (e.g., video/*, application/pdf) - can be used multiple times'
    )
    file_group.add_argument(
        '--auto-mode',
        action='store_true',
        help='Automatically detect whether to do image comparison or file verification based on file extensions'
    )
    file_group.add_argument(
        '--image-extensions',
        default='jpg,jpeg,png,gif,webp,bmp,tiff',
        help='Comma-separated list of image extensions for auto-mode detection (default: jpg,jpeg,png,gif,webp,bmp,tiff)'
    )
    
    parser.add_argument(
        '--no-webp',
        action='store_true',
        help='Disable WebP support'
    )
    parser.add_argument(
        '--no-cache',
        action='store_true',
        help='Disable cache'
    )
    parser.add_argument(
        '--image-storage',
        choices=['base64', 'files'],
        default='base64',
        help='How to store images in HTML report: base64 (embedded) or files (separate files, default: base64)'
    )
    
    # Parallel processing options
    parallel_group = parser.add_argument_group('Parallel Processing Options')
    parallel_group.add_argument(
        '--max-workers',
        type=int,
        help='Maximum number of parallel workers (default: min(32, number of URLs))'
    )
    parallel_group.add_argument(
        '--batch-size',
        type=int,
        help='Number of URLs to process in each batch (default: max_workers * 2)'
    )
    parallel_group.add_argument(
        '--download-workers',
        type=int,
        help='Number of parallel download workers (default: max_workers / 2)'
    )
    parallel_group.add_argument(
        '--comparison-workers',
        type=int,
        help='Number of parallel comparison workers (default: max_workers / 2)'
    )
    parallel_group.add_argument(
        '--pause',
        type=float,
        metavar='SECONDS',
        help='Pause duration between original and comparison downloads (useful for cache invalidation)'
    )
    
    # Debug options
    debug_group = parser.add_argument_group('Debug Options')
    debug_group.add_argument(
        '--debug',
        action='store_true',
        help='Enable debug logging'
    )
    debug_group.add_argument(
        '--verbose',
        '-v',
        action='store_true',
        help='Enable verbose output'
    )
    
    # URL extraction options
    url_extraction_group = parser.add_argument_group('URL Extraction Options')
    url_extraction_group.add_argument(
        '--dry-run',
        action='store_true',
        help='Only process URLs without downloading/comparing images (useful for URL extraction)'
    )
    url_extraction_group.add_argument(
        '--output-urls',
        type=Path,
        metavar='FILE',
        help='Output original URLs to file (one per line) for cache purging'
    )
    
    return parser.parse_args()

def update_config(args: argparse.Namespace) -> Dict[str, Any]:
    """
    Update configuration based on command line arguments.
    
    Args:
        args: Parsed command line arguments
        
    Returns:
        Updated configuration
    """
    config = CONFIG.copy()
    
    # Update URL transformation settings
    # If original host is specified, automatically enable URL transformation
    if hasattr(args, 'original_host') and args.original_host:
        config['request']['original_cloud_domain'] = args.original_host
        config['request']['request_cloud_urls'] = True
        logger.info(f"Original host specified ({args.original_host}), enabling original URL transformation")
    
    if hasattr(args, 'comparison_host') and args.comparison_host:
        config['request']['comparison']['host'] = args.comparison_host
    if hasattr(args, 'cloud_channel') and args.cloud_channel:
        config['request']['comparison']['headers']['cloud-channel'] = args.cloud_channel
    
    # Parse custom headers and add them to the configuration
    if hasattr(args, 'header') and args.header:
        for header in args.header:
            if ':' in header:
                key, value = header.split(':', 1)
                key = key.strip()
                value = value.strip()
                # Add to modified_headers which are included in all requests
                config['headers']['modified_headers'][key] = value
                logger.info(f"Added custom header: {key} = {value}")
            else:
                logger.warning(f"Ignoring malformed header: {header} (expected format: key:value)")
    
    # Parse original-specific headers
    if hasattr(args, 'header_original') and args.header_original:
        if 'original_headers' not in config['headers']:
            config['headers']['original_headers'] = {}
        for header in args.header_original:
            if ':' in header:
                key, value = header.split(':', 1)
                key = key.strip()
                value = value.strip()
                config['headers']['original_headers'][key] = value
                logger.info(f"Added original-specific header: {key} = {value}")
            else:
                logger.warning(f"Ignoring malformed original header: {header} (expected format: key:value)")
    
    # Parse comparison-specific headers
    if hasattr(args, 'header_comparison') and args.header_comparison:
        if 'comparison_headers' not in config['headers']:
            config['headers']['comparison_headers'] = {}
        for header in args.header_comparison:
            if ':' in header:
                key, value = header.split(':', 1)
                key = key.strip()
                value = value.strip()
                config['headers']['comparison_headers'][key] = value
                logger.info(f"Added comparison-specific header: {key} = {value}")
            else:
                logger.warning(f"Ignoring malformed comparison header: {header} (expected format: key:value)")
    
    # Handle comparison host logic and warnings
    original_host = config['request']['original_cloud_domain']
    comparison_host = config['request']['comparison']['host']
    
    # If no comparison host was provided in args, use the original host from URLs (no transformation)
    if not (hasattr(args, 'comparison_host') and args.comparison_host):
        # Don't transform - use original hosts from URLs as-is
        config['request']['comparison']['host'] = None  # This signals to use original host
        logger.info(f"No comparison host specified, will use original hosts from URLs as-is")
        
        # Warn if comparison-specific headers or cloud-channel are set when using same hosts
        has_comparison_headers = (
            (hasattr(args, 'header_comparison') and args.header_comparison) or
            (hasattr(args, 'cloud_channel') and args.cloud_channel)
        )
        if has_comparison_headers:
            logger.warning(
                f"No comparison host specified (using original hosts) but comparison-specific "
                f"headers are provided. These headers will only be used for comparison requests."
            )
    
    # Update comparison settings
    if args.threshold is not None:
        config['image_comparison']['similarity_threshold'] = args.threshold
    if args.tolerance is not None:
        config['image_comparison']['tolerance'] = args.tolerance if 0 <= args.tolerance <= 100 else 5.0
        
    # Update file verification settings
    config['file_verification'] = {
        'enabled': args.verify_files or args.auto_mode,
        'max_download_size': args.max_download_size,
        'use_head_requests': args.use_head_requests,
        'content_type_filters': args.content_type_filter or [],
        'auto_mode': args.auto_mode,
        'image_extensions': [ext.strip().lower() for ext in args.image_extensions.split(',')]
    }
    
    # Update request settings
    config['request']['webp_enabled'] = not args.no_webp
    config['request']['invalidate_cache'] = args.no_cache
    
    # Update URL extraction settings
    config['url_extraction'] = {
        'dry_run': getattr(args, 'dry_run', False),
        'output_urls_file': getattr(args, 'output_urls', None),
    }
    
    # Set pause if requested
    if hasattr(args, 'pause') and args.pause is not None:
        config['request']['pause_between_requests'] = args.pause
    
    # Set image storage option
    if hasattr(args, 'image_storage') and args.image_storage:
        config['image_storage'] = args.image_storage
    
    # Set protocol options
    if hasattr(args, 'force_protocol') and args.force_protocol:
        config['request']['force_protocol'] = args.force_protocol
    
    # Update parallel processing settings
    if hasattr(args, 'max_workers') and args.max_workers is not None:
        config['parallel_processing']['max_workers'] = args.max_workers
    if hasattr(args, 'batch_size') and args.batch_size is not None:
        config['parallel_processing']['batch_size'] = args.batch_size
    if hasattr(args, 'download_workers') and args.download_workers is not None:
        config['parallel_processing']['download_workers'] = args.download_workers
    if hasattr(args, 'comparison_workers') and args.comparison_workers is not None:
        config['parallel_processing']['comparison_workers'] = args.comparison_workers
    
    # Update output directory if provided
    if hasattr(args, 'output') and args.output:
        output_dir = Path(args.output)
        config['output']['reports_dir'] = output_dir
        config['output']['diffs_dir'] = output_dir / 'diffs'
        config['output']['progress_file'] = output_dir / 'progress.json'
    
    # Update logging level if debug mode
    if hasattr(args, 'debug') and args.debug:
        config['logging']['level'] = 'DEBUG'
    if hasattr(args, 'verbose') and args.verbose:
        config['logging']['verbose'] = True
    
    # Parse append-param arguments into a dict
    append_params = {}
    if hasattr(args, 'append_param') and args.append_param:
        for param in args.append_param:
            if '=' in param:
                k, v = param.split('=', 1)
                append_params[k] = v
    config['request']['append_params'] = append_params
    # Remove old debug/invalidate param flags if present
    config['request'].pop('append_debug_param', None)
    config['request'].pop('append_invalidate_param', None)
    
    return config

def get_urls(
    args: argparse.Namespace,
    url_handler: URLHandler,
    curl_handler: Optional[CurlHandler] = None
) -> Dict[str, str]:
    """
    Get URLs to process based on input arguments.
    
    Args:
        args: Parsed command line arguments
        url_handler: URL handler instance
        curl_handler: Optional CURL handler instance
        
    Returns:
        Dictionary mapping original URLs to their transformed versions
    """
    # Get the list of URLs based on input type
    urls = []
    if args.urls:
        urls = args.urls
    elif args.file:
        urls = url_handler.extract_urls_from_file(args.file)
    elif args.curl and curl_handler:
        urls = curl_handler.extract_urls_from_curl(args.curl)
        logger.info(f"Extracted {len(urls)} URLs from curl command")
    elif args.curl_file and curl_handler:
        urls = curl_handler.extract_urls_from_curl_file(args.curl_file)
        logger.info(f"Extracted {len(urls)} URLs from curl file")
    
    if not urls:
        return {}
    
    # Show original URLs before any transformation
    print(f"\n📋 Found {len(urls)} original URLs (before transformation):")
    for url in urls:
        print(url)
    
    logger.info(f"🔄 Processing {len(urls)} URLs...")
    
    # Append params only to initial URLs
    append_params = url_handler.config['request'].get('append_params', {})
    if append_params:
        logger.info(f"📝 Appending parameters: {append_params}")
        urls = [append_params_to_url(url, append_params) for url in urls]
    
    # Process URLs to get both original and comparison versions
    url_mapping = {}
    start_time = datetime.now()
    
    for i, url in enumerate(urls, 1):
        # Show progress every 100 URLs or at milestones
        if i % 100 == 0 or i in [1, 10, 50] or i == len(urls):
            logger.info(f"🔄 URL Processing: {i}/{len(urls)} ({(i/len(urls)*100):.1f}%)")
        
        # Get original version (with or without cloud domain based on request_cloud_urls)
        original = url_handler.process_url_fast(url, is_comparison=False)
        if not original:
            continue
            
        # Get comparison version (always with comparison host)
        comparison = url_handler.process_url_fast(url, is_comparison=True)
        if not comparison:
            continue
            
        # Map original URL to comparison URL
        url_mapping[original] = comparison
    
    processing_time = datetime.now() - start_time
    logger.info(f"✅ URL processing complete: {len(url_mapping)} valid pairs in {str(processing_time).split('.')[0]}")
    logger.info(f"Processed {len(url_mapping)} URL pairs for comparison")
    return url_mapping

def download_images(
    urls: Dict[str, str],
    api_client: APIClient,
    use_webp: bool = True
) -> Dict[str, RequestResult]:
    """
    Download images from URLs.
    
    Args:
        urls: Dictionary mapping original URLs to their transformed versions
        api_client: API client instance
        use_webp: Whether to use WebP
        
    Returns:
        Dictionary mapping original URLs to download results
    """
    logger.info(f"Downloading {len(urls)} images...")
    # Download only the original URLs (already have params appended if needed)
    return api_client.download_images(list(urls.keys()), use_webp)

def validate_base64_image(base64_str: str) -> Tuple[bool, Optional[str]]:
    """
    Validate base64 image data.
    
    Args:
        base64_str: Base64 encoded string to validate
        
    Returns:
        Tuple of (is_valid, error_message)
    """
    if not base64_str:
        return False, "Empty base64 string"
    
    try:
        # Try to decode a small portion to verify it's valid base64
        base64.b64decode(base64_str[:100])
        return True, None
    except Exception as e:
        return False, f"Invalid base64 data: {str(e)}"

def image_to_base64(image_data: bytes) -> str:
    """
    Convert image data to base64 string with validation.
    
    Args:
        image_data: Raw image data in bytes
        
    Returns:
        Base64 encoded string of the image
        
    Raises:
        ValueError: If image data is invalid or conversion fails
    """
    if not image_data:
        logger.error("Empty image data provided for base64 conversion")
        raise ValueError("Empty image data")
        
    try:
        base64_str = base64.b64encode(image_data).decode('utf-8')
        is_valid, error = validate_base64_image(base64_str)
        if not is_valid:
            logger.error(f"Invalid base64 conversion: {error}")
            raise ValueError(error)
        logger.debug(f"Successfully converted image to base64 (length: {len(base64_str)})")
        return base64_str
    except Exception as e:
        logger.error(f"Failed to convert image to base64: {e}")
        raise ValueError(f"Base64 conversion failed: {str(e)}")

def image_to_base64_fast(image_data: bytes, max_size_kb: int = 500) -> Optional[str]:
    """
    Convert image data to base64 string with size limit for better performance.
    
    Args:
        image_data: Raw image data in bytes
        max_size_kb: Maximum size in KB to convert (larger images will return None)
        
    Returns:
        Base64 encoded string of the image or None if too large
    """
    if not image_data:
        return None
        
    # Skip very large images to avoid memory issues
    size_kb = len(image_data) / 1024
    if size_kb > max_size_kb:
        logger.debug(f"Skipping base64 conversion for large image ({size_kb:.1f} KB > {max_size_kb} KB limit)")
        return None
        
    try:
        return base64.b64encode(image_data).decode('utf-8')
    except Exception as e:
        logger.error(f"Failed to convert image to base64: {e}")
        return None

class ItemProcessor:
    """Processes individual items completely: download original, download comparison, compare."""
    
    def __init__(
        self,
        api_client: APIClient,
        image_processor: ImageProcessor,
        output_dir: Path,
        config: Dict[str, Any],
        image_storage: str = 'base64'
    ):
        """
        Initialize the item processor.
        
        Args:
            api_client: API client for downloads
            image_processor: Image processing instance
            output_dir: Output directory for files
            config: Configuration dictionary
            image_storage: How to store images ('base64' or 'files')
        """
        self.api_client = api_client
        self.image_processor = image_processor
        self.output_dir = output_dir
        self.config = config
        self.image_storage = image_storage
        self.pause_duration = config['request'].get('pause_between_requests', 0)
        
        # File verification setup
        self.file_checker = FileAccessChecker(config)
        self.file_verification_enabled = config.get('file_verification', {}).get('enabled', False)
        
        logger.debug(f"ItemProcessor initialized with file verification: {self.file_verification_enabled}")
        
        # Create images directory for file storage
        if self.image_storage == 'files':
            self.images_dir = output_dir / 'images'
            self.images_dir.mkdir(exist_ok=True)
    
    def clean_filename(self, url: str) -> str:
        """
        Clean URL to create a valid filename by removing query parameters and invalid characters.
        
        Args:
            url: URL to extract filename from
        
        Returns:
            Clean filename suitable for saving
        """
        try:
            # Parse the URL to get the path without query parameters
            parsed = urlparse(url)
            # Get the filename part (last segment of path)
            filename = parsed.path.split('/')[-1]
            
            # URL decode any encoded characters
            filename = unquote(filename)
            
            # If no filename in path, use a generic name
            if not filename or filename == '/':
                filename = 'image'
            
            # Remove or replace invalid filesystem characters
            filename = re.sub(r'[<>:"/\\|?*]', '_', filename)
            
            # Ensure it has an extension
            if '.' not in filename:
                filename += '.jpg'  # Default extension
                
            return filename
        except Exception as e:
            logger.warning(f"Failed to clean filename from {url}: {e}")
            return 'image.jpg'
    
    def save_image_file(self, image_data: bytes, filename: str) -> str:
        """
        Save image data to a file and return the relative path.
        
        Args:
            image_data: Raw image data
            filename: Filename to save as
            
        Returns:
            Relative path to the saved file
        """
        if not image_data:
            return None
            
        try:
            file_path = self.images_dir / filename
            with open(file_path, 'wb') as f:
                f.write(image_data)
            # Return relative path for HTML
            return f"images/{filename}"
        except Exception as e:
            logger.error(f"Failed to save image file {filename}: {e}")
            return None
    
    def process_item(self, item_data: Tuple[str, str, int]) -> ImageComparison:
        """
        Process a single URL pair (original and comparison).
        
        Args:
            item_data: Tuple of (original_url, comparison_url, item_index)
            
        Returns:
            ImageComparison result
        """
        original_url, comparison_url, item_index = item_data
        
        try:
            # Determine processing mode
            processing_mode = self.file_checker.determine_processing_mode(original_url)
            logger.debug(f"[{item_index}] Processing mode: {processing_mode} for {original_url}")
            
            if processing_mode == ProcessingMode.FILE_VERIFICATION:
                return self._process_file_verification(original_url, comparison_url, item_index)
            else:
                return self._process_image_comparison(original_url, comparison_url, item_index)
                
        except Exception as e:
            logger.error(f"[{item_index}] Unexpected error processing {original_url}: {str(e)}", exc_info=True)
            return ImageComparison(
                original_url=original_url,
                new_url=comparison_url,
                is_similar=False,
                similarity=0.0,
                diff_path=None,
                original_size=(0, 0),
                new_size=(0, 0),
                error=f"Processing error: {str(e)}",
                metadata={
                    'processing_mode': 'error',
                    'error_type': 'processing_error'
                }
            )
    
    def _process_file_verification(self, original_url: str, comparison_url: str, item_index: int) -> ImageComparison:
        """
        Process file verification for non-image files.
        
        Args:
            original_url: Original URL
            comparison_url: Comparison URL  
            item_index: Item index for logging
            
        Returns:
            ImageComparison result with file verification data
        """
        file_config = self.config.get('file_verification', {})
        max_bytes = file_config.get('max_download_size', 1024)
        use_head = file_config.get('use_head_requests', False)
        
        # Verify original file
        logger.debug(f"[{item_index}] Verifying original file: {original_url}")
        original_result = self.api_client.verify_file_access(
            original_url, 
            max_bytes=max_bytes, 
            use_head=use_head,
            is_comparison=False
        )
        
        # Pause between requests if configured
        if self.pause_duration > 0:
            logger.debug(f"[{item_index}] Pausing {self.pause_duration}s for cache invalidation")
            time.sleep(self.pause_duration)
        
        # Verify comparison file
        logger.debug(f"[{item_index}] Verifying comparison file: {comparison_url}")
        comparison_result = self.api_client.verify_file_access(
            comparison_url,
            max_bytes=max_bytes,
            use_head=use_head, 
            is_comparison=True
        )
        
        # Analyze results
        file_result = self.file_checker.verify_file_access(original_result, comparison_result)
        
        # Determine if files are "similar" based on accessibility and content type
        is_similar = (
            file_result.original_accessible and 
            file_result.comparison_accessible and 
            file_result.content_type_match
        )
        
        # Calculate similarity percentage
        similarity = 100.0 if is_similar else 0.0
        if file_result.original_accessible and file_result.comparison_accessible:
            if file_result.content_type_match:
                # Both accessible with matching content type
                similarity = 95.0  # High but not perfect since we can't compare actual content
            else:
                # Both accessible but different content types
                similarity = 50.0
        
        # Create metadata
        metadata = {
            'processing_mode': 'file_verification',
            'original_accessible': file_result.original_accessible,
            'comparison_accessible': file_result.comparison_accessible,
            'content_type_match': file_result.content_type_match,
            'size_comparison': file_result.size_comparison,
            'error_details': file_result.error_details,
            'time_without_headers': original_result.elapsed_time,
            'time_with_headers': comparison_result.elapsed_time,
        }
        
        # Add content info to metadata
        if file_result.original_info:
            metadata.update({
                'original_content_type': file_result.original_info.content_type,
                'original_content_length': file_result.original_info.content_length,
                'original_filename': file_result.original_info.filename,
                'original_file_signature': file_result.original_info.file_signature,
            })
        
        if file_result.comparison_info:
            metadata.update({
                'comparison_content_type': file_result.comparison_info.content_type,
                'comparison_content_length': file_result.comparison_info.content_length,
                'comparison_filename': file_result.comparison_info.filename,
                'comparison_file_signature': file_result.comparison_info.file_signature,
            })
        
        # Add failure analysis if needed
        if file_result.original_failure:
            metadata['original_failure'] = file_result.original_failure.error_description
        if file_result.comparison_failure:
            metadata['comparison_failure'] = file_result.comparison_failure.error_description
        
        # Determine error message
        error_msg = None
        if not file_result.original_accessible and not file_result.comparison_accessible:
            error_msg = "Both files inaccessible"
        elif not file_result.original_accessible:
            error_msg = f"Original file inaccessible: {file_result.error_details.get('original', 'Unknown error')}"
        elif not file_result.comparison_accessible:
            error_msg = f"Comparison file inaccessible: {file_result.error_details.get('comparison', 'Unknown error')}"
        elif not file_result.content_type_match:
            error_msg = "Content type mismatch"
        
        logger.info(
            f"[{item_index}] File verification complete: {original_url} "
            f"({'accessible' if file_result.original_accessible else 'inaccessible'} vs "
            f"{'accessible' if file_result.comparison_accessible else 'inaccessible'}, "
            f"{similarity:.1f}%)"
        )
        
        return ImageComparison(
            original_url=original_url,
            new_url=comparison_url,
            is_similar=is_similar,
            similarity=similarity,
            diff_path=None,  # No diff for file verification
            original_size=(0, 0),  # No image dimensions for files
            new_size=(0, 0),  # No image dimensions for files
            error=error_msg,
            metadata=metadata
        )
    
    def _process_image_comparison(self, original_url: str, comparison_url: str, item_index: int) -> ImageComparison:
        """
        Process image comparison for image files.
        
        Args:
            original_url: Original URL
            comparison_url: Comparison URL  
            item_index: Item index for logging
            
        Returns:
            ImageComparison result with image comparison data
        """
        try:
            # Download original image
            logger.debug(f"[{item_index}] Downloading original: {original_url}")
            original_result = self.api_client.download_image(original_url, is_comparison=False)
            
            # Pause between downloads if configured (for cache invalidation)
            if self.pause_duration > 0:
                logger.debug(f"[{item_index}] Pausing {self.pause_duration}s for cache invalidation")
                time.sleep(self.pause_duration)
            
            # Download comparison image
            logger.debug(f"[{item_index}] Downloading comparison: {comparison_url}")
            comparison_result = self.api_client.download_image(comparison_url, is_comparison=True)
            
            # Create comparison result
            if not original_result.success:
                # Extract metadata from comparison image if it was successful
                comparison_size = (0, 0)
                comparison_base64 = None
                comparison_path = None
                comparison_format = None
                
                if comparison_result.success and comparison_result.data:
                    try:
                        # Load image to get size and format
                        comparison_img = self.image_processor.load_image(comparison_result.data)
                        comparison_size = comparison_img.size
                        comparison_format = comparison_img.format
                        
                        # Handle image storage
                        if self.image_storage == 'base64':
                            comparison_base64 = image_to_base64_fast(comparison_result.data)
                        elif self.image_storage == 'files':
                            comparison_filename = f"item_{item_index}_comparison_{self.clean_filename(comparison_url)}"
                            comparison_path = self.save_image_file(comparison_result.data, comparison_filename)
                    except Exception as e:
                        logger.error(f"[{item_index}] Failed to process comparison image metadata: {e}")
                
                comparison = ImageComparison(
                    original_url=original_url,
                    new_url=comparison_url,
                    is_similar=False,
                    similarity=0.0,
                    diff_path=None,
                    original_size=(0, 0),
                    new_size=comparison_size,
                    error=original_result.error,
                    metadata={
                        'processing_mode': 'image_comparison',
                        'status_code': original_result.status_code,
                        'original_image': None,
                        'new_image': comparison_base64,
                        'diff_image': None,
                        'original_image_path': None,
                        'new_image_path': comparison_path,
                        'diff_image_path': None,
                        'image_storage': self.image_storage,
                        'original_format': None,
                        'new_format': comparison_format,
                        'time_without_headers': original_result.elapsed_time,
                        'time_with_headers': comparison_result.elapsed_time,
                        'primary_size': "N/A",
                        'secondary_size': f"{len(comparison_result.data)/1024:.1f} KB" if comparison_result.data else "N/A"
                    }
                )
            elif not comparison_result.success:
                # Extract metadata from original image since it was successful
                original_size = (0, 0)
                original_base64 = None
                original_path = None
                original_format = None
                
                if original_result.success and original_result.data:
                    try:
                        # Load image to get size and format
                        original_img = self.image_processor.load_image(original_result.data)
                        original_size = original_img.size
                        original_format = original_img.format
                        
                        # Handle image storage
                        if self.image_storage == 'base64':
                            original_base64 = image_to_base64_fast(original_result.data)
                        elif self.image_storage == 'files':
                            original_filename = f"item_{item_index}_original_{self.clean_filename(original_url)}"
                            original_path = self.save_image_file(original_result.data, original_filename)
                    except Exception as e:
                        logger.error(f"[{item_index}] Failed to process original image metadata: {e}")
                
                comparison = ImageComparison(
                    original_url=original_url,
                    new_url=comparison_url,
                    is_similar=False,
                    similarity=0.0,
                    diff_path=None,
                    original_size=original_size,
                    new_size=(0, 0),
                    error=comparison_result.error,
                    metadata={
                        'processing_mode': 'image_comparison',
                        'status_code': comparison_result.status_code,
                        'original_image': original_base64,
                        'new_image': None,
                        'diff_image': None,
                        'original_image_path': original_path,
                        'new_image_path': None,
                        'diff_image_path': None,
                        'image_storage': self.image_storage,
                        'original_format': original_format,
                        'new_format': None,
                        'time_without_headers': original_result.elapsed_time,
                        'time_with_headers': comparison_result.elapsed_time,
                        'primary_size': f"{len(original_result.data)/1024:.1f} KB" if original_result.data else "N/A",
                        'secondary_size': "N/A"
                    }
                )
            else:
                # Compare images
                logger.debug(f"[{item_index}] Comparing images")
                comp_result = self.image_processor.compare_images(
                    original_data=original_result.data,
                    new_data=comparison_result.data,
                    output_dir=self.output_dir,
                    image_name=f"item_{item_index}_{self.clean_filename(original_url)}"
                )
                
                # Convert images to base64 (only if not skipping for performance)
                original_base64 = None
                comparison_base64 = None
                diff_base64 = None
                
                # Handle original image
                original_path = None
                if self.image_storage == 'base64':
                    original_base64 = image_to_base64_fast(original_result.data) if original_result.data else None
                elif self.image_storage == 'files' and original_result.data:
                    original_filename = f"item_{item_index}_original_{self.clean_filename(original_url)}"
                    original_path = self.save_image_file(original_result.data, original_filename)
                
                # Handle comparison image  
                comparison_path = None
                if self.image_storage == 'base64':
                    comparison_base64 = image_to_base64_fast(comparison_result.data) if comparison_result.data else None
                elif self.image_storage == 'files' and comparison_result.data:
                    comparison_filename = f"item_{item_index}_comparison_{self.clean_filename(comparison_url)}"
                    comparison_path = self.save_image_file(comparison_result.data, comparison_filename)
                
                # Handle diff image
                diff_path = None
                if not comp_result.is_similar and comp_result.diff_image:
                    if self.image_storage == 'base64':
                        try:
                            buffered = io.BytesIO()
                            comp_result.diff_image.save(buffered, format='PNG')
                            diff_base64 = image_to_base64_fast(buffered.getvalue())
                        except Exception as e:
                            logger.error(f"[{item_index}] Failed to convert diff image to base64: {e}")
                    elif self.image_storage == 'files':
                        try:
                            buffered = io.BytesIO()
                            comp_result.diff_image.save(buffered, format='PNG')
                            diff_filename = f"item_{item_index}_diff.png"
                            diff_path = self.save_image_file(buffered.getvalue(), diff_filename)
                        except Exception as e:
                            logger.error(f"[{item_index}] Failed to save diff image file: {e}")
                
                # Create comparison result
                comparison = ImageComparison(
                    original_url=original_url,
                    new_url=comparison_url,
                    is_similar=comp_result.is_similar,
                    similarity=comp_result.similarity,
                    diff_path=str(comp_result.diff_path) if comp_result.diff_path else None,
                    original_size=comp_result.original_size,
                    new_size=comp_result.new_size,
                    error=None,
                    metadata={
                        'processing_mode': 'image_comparison',
                        **comp_result.metadata,
                        'original_image': original_base64,
                        'new_image': comparison_base64,
                        'diff_image': diff_base64,
                        'original_image_path': original_path,
                        'new_image_path': comparison_path,
                        'diff_image_path': diff_path,
                        'image_storage': self.image_storage,
                        'diff_format': 'png',
                        'time_without_headers': original_result.elapsed_time,
                        'time_with_headers': comparison_result.elapsed_time,
                        'primary_size': f"{len(original_result.data)/1024:.1f} KB" if original_result.data else "N/A",
                        'secondary_size': f"{len(comparison_result.data)/1024:.1f} KB" if comparison_result.data else "N/A"
                    }
                )
            
            logger.info(
                f"[{item_index}] Processed: {original_url} "
                f"({'similar' if comparison.is_similar else 'different'}, "
                f"{comparison.similarity:.2f}%)"
            )
            
            return comparison
                
        except Exception as e:
            logger.error(f"[{item_index}] Error processing item {original_url}: {e}")
            return ImageComparison(
                original_url=original_url,
                new_url=comparison_url,
                is_similar=False,
                similarity=0.0,
                diff_path=None,
                original_size=(0, 0),
                new_size=(0, 0),
                error=str(e),
                metadata={
                    'original_image': None,
                    'new_image': None,
                    'diff_image': None
                }
            )

def display_progress(current: int, total: int, start_time: datetime, operation: str = "Processing"):
    """
    Display progress information with estimated time remaining.
    
    Args:
        current: Current progress count
        total: Total items to process
        start_time: When the operation started
        operation: Description of the operation
    """
    if total == 0:
        return
    
    percentage = (current / total) * 100
    elapsed = datetime.now() - start_time
    
    if current > 0:
        avg_time_per_item = elapsed.total_seconds() / current
        remaining_items = total - current
        eta_seconds = avg_time_per_item * remaining_items
        eta = timedelta(seconds=int(eta_seconds))
        
        logger.info(
            f"{operation}: {current}/{total} ({percentage:.1f}%) | "
            f"Elapsed: {str(elapsed).split('.')[0]} | "
            f"ETA: {str(eta)} | "
            f"Avg: {avg_time_per_item:.2f}s/item"
        )
    else:
        logger.info(f"{operation}: {current}/{total} ({percentage:.1f}%) | Starting...")

def process_images_item_by_item(
    url_mapping: Dict[str, str],
    api_client: APIClient,
    image_processor: ImageProcessor,
    url_handler: URLHandler,
    output_dir: Path,
    max_workers: Optional[int] = None,
    image_storage: str = 'base64'
) -> List[ImageComparison]:
    """
    Process images item by item: download original, download comparison, compare, save incrementally.
    
    Args:
        url_mapping: Dictionary mapping original URLs to comparison URLs
        api_client: API client instance
        image_processor: Image processor instance
        url_handler: URL handler instance
        output_dir: Directory to save diff images
        max_workers: Maximum number of parallel workers
        image_storage: How to store images ('base64' or 'files')
        
    Returns:
        List of comparison results
    """
    total_images = len(url_mapping)
    start_time = datetime.now()
    
    logger.info(f"🚀 Starting item-by-item processing of {total_images} images")
    logger.info(f"⚙️ Using max_workers={max_workers}, image_storage={image_storage}")
    
    # Create item processor
    processor = ItemProcessor(
        api_client=api_client,
        image_processor=image_processor,
        output_dir=output_dir,
        config=url_handler.config,
        image_storage=image_storage
    )
    
    # Prepare item data: (original_url, comparison_url, item_index)
    item_data_list = [
        (original_url, comparison_url, i)
        for i, (original_url, comparison_url) in enumerate(url_mapping.items(), 1)
    ]
    
    # Process items in parallel
    comparisons = []
    processed_count = 0
    save_interval = 10  # Save progress every 10 items (more frequent updates)
    
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # Submit all processing tasks
        future_to_item = {
            executor.submit(processor.process_item, item_data): item_data
            for item_data in item_data_list
        }
        
        # Process completed tasks as they finish
        for future in as_completed(future_to_item):
            item_data = future_to_item[future]
            original_url, comparison_url, item_index = item_data
            
            try:
                comparison = future.result()
                comparisons.append(comparison)
                processed_count += 1
                
                # Show progress
                if processed_count % 10 == 0 or processed_count in [1, 5] or processed_count == total_images:
                    display_progress(processed_count, total_images, start_time, "Item Processing")
                
                # Save incremental progress (now every 10 items)
                if processed_count % save_interval == 0 or processed_count == total_images:
                    save_incremental_progress(comparisons, output_dir, start_time, processed_count, total_images)
                
            except Exception as e:
                logger.error(f"Error processing item result for {original_url}: {e}")
                # Create error comparison
                comparison = ImageComparison(
                    original_url=original_url,
                    new_url=comparison_url,
                    is_similar=False,
                    similarity=0.0,
                    diff_path=None,
                    original_size=(0, 0),
                    new_size=(0, 0),
                    error=f"Result processing error: {str(e)}",
                    metadata={
                        'original_image': None,
                        'new_image': None,
                        'diff_image': None
                    }
                )
                comparisons.append(comparison)
                processed_count += 1
    
    total_time = datetime.now() - start_time
    similar_count = sum(1 for c in comparisons if c.is_similar)
    different_count = sum(1 for c in comparisons if not c.is_similar and not c.error)
    error_count = sum(1 for c in comparisons if c.error)
    
    logger.info(
        f"🎯 Processing complete! "
        f"Total time: {str(total_time).split('.')[0]} | "
        f"Similar: {similar_count} | Different: {different_count} | Errors: {error_count}"
    )
    
    return comparisons

def save_incremental_progress(
    comparisons: List[ImageComparison],
    output_dir: Path,
    start_time: datetime,
    processed: int,
    total: int
):
    """Save incremental progress and continuously update the same HTML report."""
    try:
        # Save progress JSON
        progress_file = output_dir / "progress.json"
        progress_data = {
            'start_time': start_time.isoformat(),
            'current_time': datetime.now().isoformat(),
            'processed': processed,
            'total': total,
            'completion_percentage': (processed / total) * 100,
            'comparisons_completed': len(comparisons),
            'similar_count': sum(1 for c in comparisons if c.is_similar),
            'different_count': sum(1 for c in comparisons if not c.is_similar and not c.error),
            'error_count': sum(1 for c in comparisons if c.error)
        }
        
        with open(progress_file, 'w') as f:
            json.dump(progress_data, f, indent=2)
        
        # Generate/update the single HTML report
        try:
            from src.report_generator import ReportGenerator
            from config.settings import CONFIG
            
            report_generator = ReportGenerator(CONFIG)
            
            # Generate HTML report (always to the same file)
            report_paths = report_generator.generate_report(
                comparisons,
                output_dir,
                start_time
            )
            
            logger.info(f"💾 Progress: {processed}/{total} items | Report updated: {report_paths['html']}")
            
        except Exception as e:
            logger.warning(f"Failed to update HTML report: {e}")
            logger.info(f"💾 Progress: {processed}/{total} items (JSON only)")
        
    except Exception as e:
        logger.warning(f"Failed to save incremental progress: {e}")

def main() -> int:
    """
    Main entry point.
    
    Returns:
        Exit code (0 for success, non-zero for failure)
    """
    try:
        # Parse arguments
        args = parse_args()
        
        # Update configuration
        config = update_config(args)
        
        # Setup logging
        setup_logger(config)
        logger.info("Starting image comparison tool...")
        
        # Initialize components
        url_handler = URLHandler(config)
        api_client = APIClient(config)
        image_processor = ImageProcessor(config)
        report_generator = ReportGenerator(config)
        error_tracker = ErrorTracker(config)
        curl_handler = CurlHandler(config)
        
        # Get URLs to process
        url_mapping = {}
        
        if args.run_problematic:
            # Run all problematic URLs
            problematic_urls = error_tracker.get_urls_to_process([], run_all_problematic=True)
            logger.info(f"Running {len(problematic_urls)} problematic URLs")
            url_mapping = url_handler.process_urls(problematic_urls)
        else:
            # Get URLs from command line, file, or curl
            url_mapping = get_urls(args, url_handler, curl_handler)
        
        if not url_mapping:
            logger.error("No valid URLs found")
            return 1
        
        # Extract and display original URLs (always show URLs list)
        original_urls = []
        for original_url, comparison_url in url_mapping.items():
            original_urls.append(original_url)
        
        # Output URLs to file if requested
        if config['url_extraction']['output_urls_file']:
            output_file = config['url_extraction']['output_urls_file']
            with open(output_file, 'w') as f:
                for url in original_urls:
                    f.write(f"{url}\n")
            logger.info(f"📝 Output {len(original_urls)} original URLs to: {output_file}")
        
        # Always show URLs list in console (clean URLs without logging prefixes)
        print(f"\n📋 Found {len(original_urls)} transformed URLs (after processing):")
        for url in original_urls:
            print(url)
        
        # Handle dry-run mode - stop here without processing images
        if config['url_extraction']['dry_run']:
            logger.info("🔍 Dry-run mode: Stopping after URL extraction (no image processing)")
            return 0
        
        # Process images in parallel
        start_time = datetime.now()
        
        # Extract parallel processing parameters from config
        parallel_config = config.get('parallel_processing', {})
        max_workers = args.max_workers if hasattr(args, 'max_workers') and args.max_workers else parallel_config.get('max_workers', min(32, len(url_mapping)))
        batch_size = args.batch_size if hasattr(args, 'batch_size') and args.batch_size else parallel_config.get('batch_size', max_workers * 2)
        
        logger.info(f"📊 Configuration: URLs={len(url_mapping)}, max_workers={max_workers}")
        logger.info(f"🖼️  Image storage: {args.image_storage}")
        
        comparisons = process_images_item_by_item(
            url_mapping=url_mapping,
            api_client=api_client,
            image_processor=image_processor,
            url_handler=url_handler,
            output_dir=args.output,
            max_workers=max_workers,
            image_storage=args.image_storage
        )
        
        # Update error tracker with results
        for comp in comparisons:
            if comp.error:
                error_tracker.save_problematic_url(
                    comp.original_url, 
                    f"Comparison error: {comp.error}"
                )
        
        # Final save (the report.html should already be up-to-date from incremental saves)
        save_incremental_progress(comparisons, args.output, start_time, len(comparisons), len(comparisons))
        
        # Generate final JSON data file  
        final_json_path = report_generator.generate_report(
            comparisons,
            args.output,
            start_time
        )['json']
        
        # Log summary
        final_html_path = args.output / "report.html"
        logger.info(f"🎯 Processing complete!")
        logger.info(f"📊 Final report: {final_html_path}")
        logger.info(f"💾 Final data: {final_json_path}")
        
        return 0
        
    except Exception as e:
        logger.error(f"Error: {e}", exc_info=True)
        return 1

if __name__ == '__main__':
    sys.exit(main()) 