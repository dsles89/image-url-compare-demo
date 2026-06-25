"""
Main entry point for the image comparison tool.
"""
import argparse
import sys
from pathlib import Path
from typing import Optional

from config.settings import load_config, CONFIG
from src.logger import setup_logging, logger

def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description='Image Comparison Tool',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Basic usage with specific arguments
  python main.py --new-url files.s.prod.ac --pause 2 --tolerance 10

  # Using --set for any config value
  python main.py --set "new_url=files.s.prod.ac" --set "pause_between_requests=2"

  # Using a custom config file
  python main.py --config config.json

  # Combining methods
  python main.py --config config.json --set "new_url=files.s.prod.ac" --pause 2
        """
    )
    
    # Add argument groups for better organization
    general_group = parser.add_argument_group('General Settings')
    image_group = parser.add_argument_group('Image Comparison Settings')
    request_group = parser.add_argument_group('Request Settings')
    
    # General Settings
    general_group.add_argument(
        '--env',
        choices=['local', 'jenkins', 'prod'],
        help='Environment to use'
    )
    general_group.add_argument(
        '--output-dir',
        help='Output directory for reports and images'
    )
    general_group.add_argument(
        '--debug',
        action='store_true',
        help='Enable debug mode'
    )
    
    # Image Comparison Settings
    image_group.add_argument(
        '--tolerance',
        type=int,
        help='Image comparison tolerance (default: 5)'
    )
    image_group.add_argument(
        '--similarity-threshold',
        type=float,
        help='Image similarity threshold (default: 98.0)'
    )
    
    # Request Settings
    request_group.add_argument(
        '--new-url',
        help='New URL to compare against'
    )
    request_group.add_argument(
        '--pause',
        type=int,
        help='Pause between requests in seconds'
    )
    request_group.add_argument(
        '--webp',
        action='store_true',
        help='Enable WebP support'
    )
    request_group.add_argument(
        '--invalidate',
        action='store_true',
        help='Invalidate cache'
    )
    
    # Special arguments
    parser.add_argument(
        '--config',
        help='Path to custom JSON config file'
    )
    parser.add_argument(
        '--set',
        action='append',
        metavar='KEY=VALUE',
        help='Set any config value (can be used multiple times)'
    )
    
    return parser.parse_args()

def setup_environment(args: argparse.Namespace) -> None:
    """Set up the environment based on configuration."""
    # Set up logging first
    setup_logging(
        log_level=CONFIG['log_level'],
        log_file=str(Path(CONFIG['output_dir']) / 'image_comparison.log'),
        debug_mode=args.debug or CONFIG['debug_mode']
    )
    
    logger.info("Setting up environment...")
    
    # Create output directory if it doesn't exist
    output_dir = Path(args.output_dir or CONFIG['output_dir'])
    output_dir.mkdir(parents=True, exist_ok=True)
    logger.debug(f"Output directory: {output_dir}")
    
    # Clean output directory if configured
    if CONFIG['storage']['clean_output_on_start']:
        logger.info("Cleaning output directory...")
        # TODO: Implement output cleaning
        pass

def main() -> Optional[int]:
    """Main entry point."""
    try:
        # Parse command line arguments
        args = parse_args()
        
        # Load configuration
        config = load_config(
            env=args.env,
            config_file=args.config,
            set_args=args.set
        )
        
        # Update config with specific arguments
        if args.output_dir:
            config['output_dir'] = args.output_dir
            logger.debug(f"Output directory set to: {args.output_dir}")
        if args.debug is not None:
            config['debug_mode'] = args.debug
            logger.debug("Debug mode enabled")
        if args.tolerance is not None:
            config['image_comparison']['tolerance'] = args.tolerance
            logger.debug(f"Tolerance set to: {args.tolerance}")
        if args.similarity_threshold is not None:
            config['image_comparison']['similarity_threshold'] = args.similarity_threshold
            logger.debug(f"Similarity threshold set to: {args.similarity_threshold}")
        if args.new_url:
            config['request']['new_url'] = args.new_url
            logger.debug(f"New URL set to: {args.new_url}")
        if args.pause is not None:
            config['request']['pause_between_requests'] = args.pause
            logger.debug(f"Pause between requests set to: {args.pause}")
        if args.webp is not None:
            config['request']['webp_enabled'] = args.webp
            logger.debug(f"WebP support {'enabled' if args.webp else 'disabled'}")
        if args.invalidate is not None:
            config['request']['invalidate_cache'] = args.invalidate
            logger.debug(f"Cache invalidation {'enabled' if args.invalidate else 'disabled'}")
        
        # Set up environment
        setup_environment(args)
        
        logger.info("Starting image comparison...")
        # TODO: Initialize components
        # TODO: Run image comparison
        # TODO: Generate report
        
        logger.info("Image comparison completed successfully")
        return 0
        
    except Exception as e:
        logger.error(f"Error: {e}", exc_info=config.get('debug_mode'))
        return 1

if __name__ == '__main__':
    sys.exit(main()) 