"""
Error tracking functionality for problematic URLs.
"""
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

from config.settings import CONFIG
from src.logger import logger

class ErrorTracker:
    """Track and manage problematic URLs."""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the error tracker.
        
        Args:
            config: Optional configuration override
        """
        self.config = config or CONFIG
        self.storage_config = self.config.get('storage', {})
        
        # Get problematic URLs file path
        self.problematic_urls_file = self.storage_config.get(
            'problematic_urls_file', 'problematic_urls.json'
        )
        if not Path(self.problematic_urls_file).is_absolute():
            # If not absolute, use relative to output directory
            output_dir = Path(self.config.get('output_dir', '.'))
            self.problematic_urls_file = output_dir / self.problematic_urls_file
        else:
            self.problematic_urls_file = Path(self.problematic_urls_file)
            
        logger.debug(f"Error tracker initialized with problematic URLs file: {self.problematic_urls_file}")
    
    def load_problematic_urls(self) -> Dict[str, Any]:
        """
        Load problematic URLs from JSON file.
        
        Returns:
            Dictionary of problematic URLs with their error data
        """
        if not self.problematic_urls_file.exists():
            logger.debug(f"Problematic URLs file not found at {self.problematic_urls_file}, creating new")
            return {}
        
        try:
            with open(self.problematic_urls_file, 'r') as f:
                data = json.load(f)
                logger.debug(f"Loaded {len(data)} problematic URLs")
                return data
        except json.JSONDecodeError:
            logger.error(f"Error reading {self.problematic_urls_file}, creating new file")
            return {}
        except Exception as e:
            logger.error(f"Error loading problematic URLs: {e}")
            return {}
    
    def save_problematic_url(self, url: str, error: str, success: bool = False) -> bool:
        """
        Save URL to problematic list only when there's an error, but keep it in the list once added.
        
        Args:
            url: The URL to save
            error: Error message (or empty string if success)
            success: Whether this was a successful request
            
        Returns:
            True if the URL was saved/updated, False otherwise
        """
        problematic_urls = self.load_problematic_urls()
        current_time = datetime.now().isoformat()
        
        # If URL is already in the list, update its status
        if url in problematic_urls:
            if success:
                # Update success information
                problematic_urls[url].update({
                    'lastSuccess': current_time,
                    'currentError': None,  # Clear current error if successful
                    'successCount': problematic_urls[url].get('successCount', 0) + 1
                })
            elif error:  # Only update if there's an actual error
                # Update error information
                problematic_urls[url].update({
                    'currentError': error,
                    'lastError': error,
                    'lastErrorDate': current_time,
                    'errorCount': problematic_urls[url].get('errorCount', 0) + 1
                })
            # Save changes
            self._save_to_file(problematic_urls)
            return True
        
        # Add new URL to problematic list only if there's an error
        if error:
            problematic_urls[url] = {
                'error': error,  # Original error
                'currentError': error,  # Current error state
                'date': current_time,
                'lastError': error,
                'lastErrorDate': current_time,
                'lastSuccess': None,
                'skipCheck': False,  # Default to not skipping
                'errorCount': 1,
                'successCount': 0
            }
            
            # Save to file
            self._save_to_file(problematic_urls)
            return True
        
        return False
    
    def mark_url_skip_check(self, url: str, skip: bool = True) -> bool:
        """
        Mark a URL as skipCheck or unmark it.
        
        Args:
            url: The URL to mark
            skip: Whether to skip this URL in future checks
            
        Returns:
            True if the URL was updated, False otherwise
        """
        problematic_urls = self.load_problematic_urls()
        if url in problematic_urls:
            problematic_urls[url]['skipCheck'] = skip
            self._save_to_file(problematic_urls)
            logger.info(f"URL {url} {'marked' if skip else 'unmarked'} as skipCheck")
            return True
        logger.warning(f"URL {url} not found in problematic URLs list")
        return False
    
    def get_skipped_urls(self) -> List[str]:
        """
        Get list of URLs that are currently marked as skipCheck.
        
        Returns:
            List of URLs to skip
        """
        problematic_urls = self.load_problematic_urls()
        skipped = [url for url, data in problematic_urls.items() if data.get('skipCheck', False)]
        logger.debug(f"Found {len(skipped)} URLs marked for skipping")
        return skipped
    
    def get_urls_to_process(self, urls: List[str], run_all_problematic: bool = False) -> List[str]:
        """
        Get URLs to process based on problematic status and run_all_problematic flag.
        
        Args:
            urls: List of URLs to potentially process
            run_all_problematic: Whether to run all problematic URLs instead
            
        Returns:
            List of URLs to process
        """
        problematic_urls = self.load_problematic_urls()
        
        if run_all_problematic:
            # Return all problematic URLs
            problematic_list = list(problematic_urls.keys())
            logger.info(f"Running {len(problematic_list)} problematic URLs from history")
            return problematic_list
        
        # Return input URLs without filtering - we track but don't skip problematic URLs
        return urls
    
    def _save_to_file(self, data: Dict[str, Any]) -> None:
        """
        Save data to the problematic URLs file.
        
        Args:
            data: Data to save
        """
        try:
            # Ensure directory exists
            self.problematic_urls_file.parent.mkdir(parents=True, exist_ok=True)
            
            with open(self.problematic_urls_file, 'w') as f:
                json.dump(data, f, indent=2)
                
            logger.debug(f"Saved {len(data)} problematic URLs to {self.problematic_urls_file}")
        except Exception as e:
            logger.error(f"Error saving problematic URLs to {self.problematic_urls_file}: {e}")