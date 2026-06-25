"""
Logging configuration for the image comparison tool.
"""
import logging
import sys
from pathlib import Path
from typing import Dict, Any, Optional

from config.settings import CONFIG

def setup_logger(config: Optional[Dict[str, Any]] = None) -> None:
    """
    Set up logging configuration.
    
    Args:
        config: Optional configuration override
    """
    # Get logging config
    log_config = (config or CONFIG)['logging']
    
    # Create logger
    logger = logging.getLogger('image_comparison')
    logger.setLevel(log_config['level'])
    
    # Clear existing handlers
    logger.handlers = []
    
    # Create formatter
    formatter = logging.Formatter(log_config['format'])
    
    # Add console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    
    # Add file handler if specified
    if log_config.get('file'):
        log_file = Path(log_config['file'])
        log_file.parent.mkdir(parents=True, exist_ok=True)
        
        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    
    # Set verbose mode
    if log_config.get('verbose'):
        logger.setLevel(logging.DEBUG)
        for handler in logger.handlers:
            handler.setLevel(logging.DEBUG)

# Create logger instance
logger = logging.getLogger('image_comparison')

# Set default level if not configured
if not logger.handlers:
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    ))
    logger.addHandler(handler) 