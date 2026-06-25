"""
Image processing and comparison functionality.
"""
import io
from pathlib import Path
from typing import Optional, Tuple, Dict, Any
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageChops, ImageStat, ExifTags

from config.settings import CONFIG
from src.logger import logger

@dataclass
class ComparisonResult:
    """Results of an image comparison."""
    is_similar: bool
    similarity: float
    diff_image: Optional[Image.Image]
    diff_path: Optional[Path]
    original_size: Tuple[int, int]
    new_size: Tuple[int, int]
    orientation_match: bool
    original_orientation: Optional[int]
    new_orientation: Optional[int]
    orientation_difference: Optional[str]
    metadata: Dict[str, Any]

class ImageProcessor:
    """Handles image processing and comparison operations."""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the image processor.
        
        Args:
            config: Optional configuration override
        """
        self.config = config or CONFIG
        self.image_config = self.config['image_comparison']
        logger.debug("Image processor initialized")
    
    def get_image_orientation(self, image: Image.Image) -> Optional[int]:
        """
        Extract EXIF orientation data from image.
        
        Args:
            image: PIL Image object
            
        Returns:
            Orientation value (1=normal, 3=180°, 6=90°CW, 8=270°CW) or None if no EXIF data
        """
        try:
            exif = image._getexif()
            if exif is not None:
                # EXIF orientation tag is 274 (0x0112)
                orientation = exif.get(274)
                if orientation:
                    logger.debug(f"Image orientation: {orientation}")
                    return orientation
        except Exception as e:
            logger.debug(f"No EXIF orientation data available: {e}")
        return None
    
    def describe_orientation_difference(self, orig_orientation: Optional[int], new_orientation: Optional[int]) -> str:
        """
        Describe the difference between two orientation values.
        
        Args:
            orig_orientation: Original image orientation
            new_orientation: New image orientation
            
        Returns:
            Human-readable description of orientation difference
        """
        orientation_names = {
            1: "Normal (0°)",
            2: "Mirrored horizontal",
            3: "Rotated 180°",
            4: "Mirrored vertical", 
            5: "Mirrored horizontal + rotated 90° CCW",
            6: "Rotated 90° CW",
            7: "Mirrored horizontal + rotated 90° CW",
            8: "Rotated 90° CCW"
        }
        
        if orig_orientation is None and new_orientation is None:
            return "Both images have no orientation data"
        elif orig_orientation is None:
            return f"Original has no orientation data, new image: {orientation_names.get(new_orientation, f'Unknown ({new_orientation})')}"
        elif new_orientation is None:
            return f"New image has no orientation data, original: {orientation_names.get(orig_orientation, f'Unknown ({orig_orientation})')}"
        elif orig_orientation == new_orientation:
            return f"Same orientation: {orientation_names.get(orig_orientation, f'Unknown ({orig_orientation})')}"
        else:
            orig_name = orientation_names.get(orig_orientation, f'Unknown ({orig_orientation})')
            new_name = orientation_names.get(new_orientation, f'Unknown ({new_orientation})')
            return f"Orientation mismatch: {orig_name} vs {new_name}"
    
    def load_image(self, image_data: bytes) -> Image.Image:
        """
        Load an image from bytes.
        
        Args:
            image_data: Raw image data
            
        Returns:
            PIL Image object
            
        Raises:
            ValueError: If image data is invalid
        """
        try:
            return Image.open(io.BytesIO(image_data))
        except Exception as e:
            logger.error(f"Failed to load image: {e}")
            raise ValueError(f"Invalid image data: {e}")
    
    def prepare_image(self, image: Image.Image) -> Image.Image:
        """
        Prepare image for comparison by preserving color mode.
        
        Args:
            image: Input image
            
        Returns:
            Processed image
        """
        # Save the original color mode for metadata
        original_mode = image.mode
        logger.debug(f"Image color mode: {original_mode}")
        
        # For comparison, we need compatible modes but try to preserve color information
        if image.mode not in ('RGB', 'L', 'CMYK'):
            # Only convert non-standard modes that might cause comparison issues
            logger.debug(f"Converting image from {image.mode} to RGB for comparison")
            image = image.convert('RGB')
        
        return image
    
    def calculate_similarity(self, img1: Image.Image, img2: Image.Image) -> float:
        """
        Calculate similarity between two images.
        
        Args:
            img1: First image
            img2: Second image
            
        Returns:
            Similarity percentage (0-100)
        """
        # Ensure images are the same size
        # if img1.size != img2.size:
        #     logger.debug(f"Resizing images to match: {img1.size} -> {img2.size}")
        #     img2 = img2.resize(img1.size, Image.Resampling.LANCZOS)
        
        # Calculate difference
        diff = ImageChops.difference(img1, img2)
        
        # Convert to numpy array for pixel-wise comparison
        diff_np = np.array(diff)
        
        # Get tolerance from config
        tolerance = self.image_config.get('tolerance', 5)
        
        # Count pixels with significant differences (above tolerance)
        significant_diff = np.sum(diff_np > tolerance)
        
        # Calculate total pixels
        total_pixels = diff_np.size
        
        # Calculate similarity percentage
        similarity = 100 * (1 - significant_diff / total_pixels)
        
        logger.debug(f"Image similarity: {similarity:.2f}%")
        return similarity
    
    def create_diff_image(
        self,
        img1: Image.Image,
        img2: Image.Image,
        output_path: Optional[Path] = None
    ) -> Tuple[Image.Image, Optional[Path]]:
        """
        Create a difference image highlighting the differences between two images.
        
        Args:
            img1: First image
            img2: Second image
            output_path: Optional path to save the diff image
            
        Returns:
            Tuple of (diff image, saved path if any)
        """
        try:
            # Ensure images are the same size
            # if img1.size != img2.size:
            #     logger.debug(f"Resizing images to match: {img1.size} -> {img2.size}")
            #     img2 = img2.resize(img1.size, Image.Resampling.LANCZOS)
            
            # Calculate difference
            diff = ImageChops.difference(img1, img2)
            
            # Convert differences to highlighted red while preserving color mode
            # First convert to L mode for proper colorization
            diff_l = diff.convert("L")
            
            # Colorize the differences - use red to highlight differences
            from PIL import ImageOps
            diff = ImageOps.colorize(diff_l, black="black", white="red")
            
            # Save if path provided
            saved_path = None
            if output_path and self.image_config['save_diffs']:
                try:
                    # Ensure parent directory exists
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    if not output_path.parent.exists():
                        raise OSError(f"Failed to create directory: {output_path.parent}")
                    
                    # Save the diff image
                    diff.save(output_path, format=self.image_config['diff_format'])
                    if not output_path.exists():
                        raise OSError(f"Failed to save diff image: {output_path}")
                    
                    saved_path = output_path
                    logger.info(f"Saved diff image to: {output_path}")
                except Exception as e:
                    logger.error(f"Error saving diff image to {output_path}: {e}")
                    # Continue without saving, but still return the diff image
            
            return diff, saved_path
        except Exception as e:
            logger.error(f"Error creating diff image: {e}")
            return None, None
    
    def compare_images(
        self,
        original_data: bytes,
        new_data: bytes,
        output_dir: Optional[Path] = None,
        image_name: Optional[str] = None
    ) -> ComparisonResult:
        """
        Compare two images and generate comparison results.
        
        Args:
            original_data: Original image data
            new_data: New image data
            output_dir: Optional directory to save diff images
            image_name: Optional name for the image (used in diff filename)
            
        Returns:
            ComparisonResult with comparison details
        """
        logger.info(f"Comparing images{' ' + image_name if image_name else ''}")
        
        # Load and prepare images
        original_img = self.prepare_image(self.load_image(original_data))
        new_img = self.prepare_image(self.load_image(new_data))
        
        # Check orientation differences
        original_orientation = self.get_image_orientation(original_img)
        new_orientation = self.get_image_orientation(new_img)
        orientation_match = original_orientation == new_orientation
        orientation_difference = self.describe_orientation_difference(original_orientation, new_orientation)
        
        # Calculate similarity
        similarity = self.calculate_similarity(original_img, new_img)
        
        # Determine if images are similar enough based on pixel similarity only
        # Orientation mismatch is tracked separately and doesn't affect similarity categorization
        is_similar = similarity >= self.image_config['similarity_threshold']
        
        # Create diff image if needed (only for low similarity, not for orientation mismatches alone)
        diff_image = None
        diff_path = None
        if not is_similar and self.image_config['save_diffs']:
            if output_dir and image_name:
                diff_path = output_dir / f"{image_name}_diff.{self.image_config['diff_format'].lower()}"
            diff_image, diff_path = self.create_diff_image(original_img, new_img, diff_path)
        
        # Prepare metadata
        metadata = {
            'original_format': original_img.format,
            'new_format': new_img.format,
            'original_mode': original_img.mode,
            'new_mode': new_img.mode,
            'tolerance': self.image_config['tolerance'],
            'threshold': self.image_config['similarity_threshold'],
            'original_orientation': original_orientation,
            'new_orientation': new_orientation,
            'orientation_match': orientation_match,
            'orientation_difference': orientation_difference
        }
        
        result = ComparisonResult(
            is_similar=is_similar,
            similarity=similarity,
            diff_image=diff_image,
            diff_path=diff_path,
            original_size=original_img.size,
            new_size=new_img.size,
            orientation_match=orientation_match,
            original_orientation=original_orientation,
            new_orientation=new_orientation,
            orientation_difference=orientation_difference,
            metadata=metadata
        )
        
        logger.info(
            f"Comparison {'passed' if is_similar else 'failed'}: "
            f"{similarity:.2f}% similar"
            f"{', orientation mismatch' if not orientation_match else ''}"
        )
        
        return result 