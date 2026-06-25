"""
Report generation functionality for image comparison results.
"""
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List, Union
from dataclasses import dataclass, asdict

from jinja2 import Environment, FileSystemLoader, select_autoescape

from config.settings import CONFIG
from src.logger import logger
from src.image_processor import ComparisonResult

class CustomJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder for complex objects."""
    def default(self, obj):
        if isinstance(obj, datetime):
            return obj.isoformat()
        elif isinstance(obj, Path):
            return str(obj)
        elif hasattr(obj, 'tolist'):  # For numpy arrays
            return obj.tolist()
        elif hasattr(obj, '__dict__'):  # For other custom objects
            return obj.__dict__
        # Handle other non-serializable types
        elif isinstance(obj, (bool, int, float, str, list, dict, tuple, type(None))):
            return obj
        # Convert any other types to strings
        return str(obj)

@dataclass
class ComparisonSummary:
    """Summary of image comparison results."""
    total_images: int
    passed_images: int
    failed_images: int
    skipped_images: int
    total_similarity: float
    start_time: datetime
    end_time: datetime
    duration: float
    config: Dict[str, Any]

    @property
    def total_urls(self) -> int:
        """Total number of URLs processed."""
        return self.total_images

    @property
    def similar_count(self) -> int:
        """Number of similar images."""
        return self.passed_images

    @property
    def different_count(self) -> int:
        """Number of different images."""
        return self.failed_images

    @property
    def error_count(self) -> int:
        """Number of errors encountered."""
        return self.skipped_images

    @property
    def success_rate(self) -> float:
        """Success rate as a percentage."""
        if self.total_images == 0:
            return 0.0
        return (self.passed_images / self.total_images) * 100

@dataclass
class ImageComparison:
    """Details of a single image comparison."""
    original_url: str
    new_url: str
    is_similar: bool
    similarity: float
    diff_path: Optional[str]
    original_size: tuple[int, int]
    new_size: tuple[int, int]
    error: Optional[str]
    metadata: Dict[str, Any]

class ReportGenerator:
    """Generates HTML reports for image comparison results."""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the report generator.
        
        Args:
            config: Optional configuration override
        """
        self.config = config or CONFIG
        self.template_dir = Path(__file__).parent / 'templates'
        self.env = Environment(
            loader=FileSystemLoader(str(self.template_dir)),
            autoescape=select_autoescape(['html', 'xml'])
        )
        logger.debug("Report generator initialized")
    
    def _create_summary(
        self,
        comparisons: List[ImageComparison],
        start_time: datetime
    ) -> ComparisonSummary:
        """
        Create summary of comparison results.
        
        Args:
            comparisons: List of comparison results
            start_time: Start time of comparison process
            
        Returns:
            ComparisonSummary with aggregated results
        """
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        
        # Count results
        total = len(comparisons)
        passed = sum(1 for c in comparisons if c.is_similar)
        failed = sum(1 for c in comparisons if not c.is_similar and not c.error)
        skipped = sum(1 for c in comparisons if c.error is not None)
        
        # Calculate average similarity
        similarities = [c.similarity for c in comparisons if not c.error]
        avg_similarity = sum(similarities) / len(similarities) if similarities else 0
        
        return ComparisonSummary(
            total_images=total,
            passed_images=passed,
            failed_images=failed,
            skipped_images=skipped,
            total_similarity=avg_similarity,
            start_time=start_time,
            end_time=end_time,
            duration=duration,
            config=self.config
        )
    
    def _save_comparison_data(
        self,
        comparisons: List[ImageComparison],
        summary: ComparisonSummary,
        output_dir: Path
    ) -> Path:
        """
        Save comparison data as JSON for later use.
        
        Args:
            comparisons: List of comparison results
            summary: Comparison summary
            output_dir: Directory to save data
            
        Returns:
            Path to saved JSON file
        """
        data = {
            'summary': asdict(summary),
            'comparisons': [asdict(c) for c in comparisons],
            'timestamp': datetime.now().isoformat()
        }
        
        json_path = output_dir / 'comparison_data.json'
        with open(json_path, 'w') as f:
            json.dump(data, f, indent=2, cls=CustomJSONEncoder)
        
        logger.debug(f"Saved comparison data to: {json_path}")
        return json_path
    
    def _get_template(self, template_name: str) -> str:
        """
        Get HTML template content.
        
        Args:
            template_name: Name of template file
            
        Returns:
            Template content as string
        """
        template_path = self.template_dir / f"{template_name}.html"
        if not template_path.exists():
            # Create default template if it doesn't exist
            self._create_default_templates()
        
        return self.env.get_template(f"{template_name}.html")
    
    def _create_default_templates(self) -> None:
        """Create default HTML templates if they don't exist."""
        templates = {
            'base.html': """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{% block title %}Image Comparison Report{% endblock %}</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 0; padding: 20px; }
        .container { max-width: 1200px; margin: 0 auto; }
        .summary { background: #f5f5f5; padding: 20px; border-radius: 5px; margin-bottom: 20px; }
        .comparison { border: 1px solid #ddd; padding: 20px; margin-bottom: 20px; border-radius: 5px; }
        .passed { border-left: 5px solid #4CAF50; }
        .failed { border-left: 5px solid #f44336; }
        .skipped { border-left: 5px solid #ff9800; }
        .images { 
            display: flex; 
            gap: 20px; 
            margin-top: 10px;
            position: relative;  /* For absolute positioning of overlay */
        }
        .image { 
            flex: 1; 
            position: relative;
        }
        .image-container {
            position: relative;
            display: inline-block;
            background: transparent;
        }
        .image-container img { 
            max-width: 100%; 
            height: auto; 
            cursor: pointer;
            transition: opacity 0.2s;
            position: relative;
            background: transparent;
        }
        .image-container:hover img {
            opacity: 0.7;  /* Slight fade to indicate hoverable */
            z-index: 1001;
        }
        .resolution-label,
        .image-size {
            position: absolute;
            background: rgba(0, 0, 0, 0.7);
            color: white;
            padding: 2px 4px;
            font-size: 0.8em;
            pointer-events: none;
        }
        .resolution-label {
            top: 0;
            left: 0;
        }

        .image-container.diff {
            background: #fff3e0;
            border-color: #ff9800;
        }
        .image-container.diff img {
            background: #fff3e0;
        }
        /* New overlay for zoomed images */
        .image-zoom-overlay {
            display: none;
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            background: rgba(0, 0, 0, 0.8);
            z-index: 9999;
            cursor: zoom-out;
            padding: 20px;
            box-sizing: border-box;
        }
        .image-zoom-overlay img {
            max-width: 90%;
            max-height: 90vh;
            margin: auto;
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            box-shadow: 0 0 20px rgba(0, 0, 0, 0.5);
        }
        .image-zoom-overlay.active {
            display: block;
        }
        .metadata { margin-top: 10px; font-size: 0.9em; color: #666; }
        .error { color: #f44336; }
        .metrics {
            font-size: 0.9em;
            color: #666;
            margin-top: 4px;
        }
        .metrics-label {
            font-weight: bold;
            color: #333;
        }
        .url-container {
            display: flex;
            flex-direction: column;
            gap: 5px;
        }
        .url-label {
            font-weight: bold;
            color: #666;
        }
        .url-display {
            font-family: monospace;
            font-size: 0.9em;
            word-wrap: break-word;
            overflow-wrap: anywhere;
        }
        .full-url {
            display: none;
            position: absolute;
            background: #fff;
            border: 1px solid #ddd;
            padding: 5px;
            z-index: 1000;
            max-width: 600px;
            word-break: break-all;
        }
        .url-wrapper {
            position: relative;
        }
        .url-wrapper:hover .full-url {
            display: block;
        }
        .filter-controls {
            margin: 20px 0;
            padding: 10px;
            background: #f5f5f5;
            border-radius: 5px;
        }
        .filter-button {
            padding: 8px 15px;
            margin: 0 5px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            background: #4CAF50;
            color: white;
        }
        .filter-button:hover {
            background: #45a049;
        }
        .filter-button.active {
            background: #2196F3;
        }
        .hidden-row {
            display: none;
        }
    </style>
    <script>
        function filterTable(filterType) {
            const rows = document.querySelectorAll('.comparison');
            const buttons = document.querySelectorAll('.filter-button');
            
            // Update button states
            buttons.forEach(btn => btn.classList.remove('active'));
            document.querySelector(`[data-filter="${filterType}"]`).classList.add('active');
            
            rows.forEach(row => {
                let show = false;
                
                switch(filterType) {
                    case 'all':
                        show = true;
                        break;
                    case 'passed':
                        show = row.classList.contains('passed');
                        break;
                    case 'failed':
                        show = row.classList.contains('failed');
                        break;
                    case 'skipped':
                        show = row.classList.contains('skipped');
                        break;
                    case 'resolution-mismatch':
                        const originalSize = row.querySelector('.original-size');
                        const newSize = row.querySelector('.new-size');
                        if (originalSize && newSize) {
                            show = originalSize.textContent !== newSize.textContent;
                        }
                        break;
                    case '404':
                        show = row.querySelector('.error')?.textContent.includes('404');
                        break;
                }
                
                row.classList.toggle('hidden-row', !show);
            });
        }
        
        function showZoomedImage(imgSrc) {
            const overlay = document.getElementById('zoomOverlay');
            const zoomedImg = document.getElementById('zoomedImage');
            zoomedImg.src = imgSrc;
            overlay.classList.add('active');
            document.body.style.overflow = 'hidden';  // Prevent scrolling
        }
        
        function closeZoom() {
            const overlay = document.getElementById('zoomOverlay');
            overlay.classList.remove('active');
            document.body.style.overflow = '';  // Restore scrolling
        }
        
        // Add click handlers to all images
        document.addEventListener('DOMContentLoaded', function() {
            document.querySelectorAll('.image-container img').forEach(img => {
                img.onclick = function(e) {
                    e.stopPropagation();
                    showZoomedImage(this.src);
                };
            });
        });
    </script>
</head>
<body>
    <div class="container">
        {% block content %}{% endblock %}
    </div>
    <div class="image-zoom-overlay" id="zoomOverlay" onclick="closeZoom()">
        <img id="zoomedImage" src="" alt="Zoomed image">
    </div>
</body>
</html>
            """,
            'report.html': """
{% extends "base.html" %}

{% block title %}Image Comparison Report - {{ summary.start_time.strftime('%Y-%m-%d %H:%M:%S') }}{% endblock %}

{% block content %}
    <h1>Image Comparison Report</h1>
    
    <div class="summary">
        <h2>Summary</h2>
        <p>Total Images: {{ summary.total_images }}</p>
        <p>High Similarity: {{ summary.passed_images }}</p>
        <p>Low Similarity: {{ summary.failed_images }}</p>
        <p>Skipped: {{ summary.skipped_images }}</p>
        <p>Average Similarity: {{ "%.2f"|format(summary.total_similarity) }}%</p>
        <p>Duration: {{ "%.2f"|format(summary.duration) }} seconds</p>
        <p>Start Time: {{ summary.start_time.strftime('%Y-%m-%d %H:%M:%S') }}</p>
        <p>End Time: {{ summary.end_time.strftime('%Y-%m-%d %H:%M:%S') }}</p>
    </div>
    
    <div class="filter-controls">
        <button class="filter-button active" data-filter="all" onclick="filterTable('all')">Show All</button>
        <button class="filter-button" data-filter="passed" onclick="filterTable('passed')">High Similarity</button>
        <button class="filter-button" data-filter="failed" onclick="filterTable('failed')">Low Similarity</button>
        <button class="filter-button" data-filter="skipped" onclick="filterTable('skipped')">Show Skipped</button>
        <button class="filter-button" data-filter="resolution-mismatch" onclick="filterTable('resolution-mismatch')">Show Resolution Mismatch</button>
        <button class="filter-button" data-filter="404" onclick="filterTable('404')">Show 404s</button>
    </div>
    
    <h2>Comparison Results</h2>
    {% for comp in comparisons %}
        <div class="comparison {{ 'passed' if comp.is_similar else 'failed' if not comp.error else 'skipped' }}">
            <h3>Image {{ loop.index }}</h3>
            
            <div class="url-container">
                <div class="url-wrapper">
                    <span class="url-label">Primary URL:</span>
                    <a href="{{ comp.original_url }}" target="_blank" class="url-display">
                        {{ trim_url(comp.original_url) }}
                        <div class="full-url">{{ comp.original_url }}</div>
                    </a>
                </div>
                <div class="url-wrapper">
                    <span class="url-label">Secondary URL:</span>
                    <a href="{{ comp.new_url }}" target="_blank" class="url-display">
                        {{ trim_url(comp.new_url) }}
                        <div class="full-url">{{ comp.new_url }}</div>
                    </a>
                </div>
            </div>
            
            <p>Status: 
                {% if comp.error %}
                    <span style="color: #ff9800;">Skipped</span>
                {% else %}
                    <span style="color: {{ '#4CAF50' if comp.is_similar else '#f44336' }};">{{ "%.1f"|format(comp.similarity) }}%</span>
                    {% if not comp.metadata.orientation_match %}
                        <span style="color: #ff9800;">⚠️ Orientation mismatch</span>
                    {% endif %}
                {% endif %}
            </p>
            <p>Similarity: {{ "%.2f"|format(comp.similarity) }}%</p>
            
            {% if comp.error %}
                <p class="error">Error: {{ comp.error }}</p>
            {% else %}
                <div class="images">
                    <div class="image">
                        <h4>Original</h4>
                        <div class="image-container">
                            <span class="resolution-label">Primary</span>
                            {% if comp.metadata.original_image %}
                                <img src="data:image/png;base64,{{ comp.metadata.original_image }}" alt="Original image">
                            {% else %}
                                <img src="{{ comp.original_url }}" alt="Original image">
                            {% endif %}
                        </div>
                        <div class="metadata">
                            <p>Size: <span class="original-size">{{ comp.original_size[0] }}x{{ comp.original_size[1] }}</span></p>
                            {% if comp.metadata.primary_size %}
                            <p>File Size: {{ comp.metadata.primary_size }}</p>
                            {% endif %}
                            {% if comp.metadata.time_without_headers %}
                            <p>Request Time: {{ comp.metadata.time_without_headers }}s</p>
                            {% endif %}
                            {% if comp.metadata.processing_time %}
                            <p>Processing Time: {{ "%.2f"|format(comp.metadata.processing_time) }}s</p>
                            {% endif %}
                        </div>
                    </div>
                    <div class="image">
                        <h4>New</h4>
                        <div class="image-container">
                            <span class="resolution-label">Secondary</span>
                            {% if comp.metadata.new_image %}
                                <img src="data:image/png;base64,{{ comp.metadata.new_image }}" alt="New image">
                            {% else %}
                                <img src="{{ comp.new_url }}" alt="New image">
                            {% endif %}
                        </div>
                        <div class="metadata">
                            <p>Size: <span class="new-size">{{ comp.new_size[0] }}x{{ comp.new_size[1] }}</span></p>
                            {% if comp.metadata.secondary_size %}
                            <p>File Size: {{ comp.metadata.secondary_size }}</p>
                            {% endif %}
                            {% if comp.metadata.time_with_headers %}
                            <p>Request Time: {{ comp.metadata.time_with_headers }}s</p>
                            {% endif %}
                        </div>
                    </div>
                    {% if comp.metadata.diff_image or comp.diff_path %}
                        <div class="image">
                            <h4>Difference</h4>
                            <div class="image-container">
                                <span class="resolution-label">Diff</span>
                                {% if comp.metadata.diff_image %}
                                    <img src="data:image/{{ comp.metadata.diff_format|default('png') }};base64,{{ comp.metadata.diff_image }}" alt="Difference image">
                                {% else %}
                                    <img src="{{ comp.diff_path }}" alt="Difference image">
                                {% endif %}
                            </div>
                        </div>
                    {% endif %}
                </div>
            {% endif %}
            
            <div class="metadata">
                <h4>Metadata</h4>
                <pre>{{ {
                    "original_format": comp.metadata.get("original_format", ""),
                    "new_format": comp.metadata.get("new_format", ""),
                    "tolerance": comp.metadata.get("tolerance", ""),
                    "threshold": comp.metadata.get("threshold", ""),
                    "status_code": comp.metadata.get("status_code", "")
                } | tojson(indent=2) }}</pre>
            </div>
        </div>
    {% endfor %}
{% endblock %}

{% macro trim_url(url) %}
    {%- set url = url.strip(',') -%}
    {%- set parts = url.split('/') -%}
    {%- set protocol = parts[0] -%}
    {%- set host = parts[2] -%}
    {%- set filename = parts[-1] -%}
    {%- if parts|length > 4 -%}
        {%- set path_start = parts[3] -%}
        {{ protocol }}//{{ host }}/{{ path_start }}/...{{ filename }}
    {%- else -%}
        {{ protocol }}//{{ host }}/{{ filename }}
    {%- endif -%}
{% endmacro %}
            """
        }
        
        # Create template directory if it doesn't exist
        self.template_dir.mkdir(parents=True, exist_ok=True)
        
        # Create template files
        for name, content in templates.items():
            template_path = self.template_dir / name
            if not template_path.exists():
                with open(template_path, 'w') as f:
                    f.write(content.strip())
                logger.debug(f"Created template: {template_path}")
    
    def generate_report(
        self,
        comparisons: List[Union[ComparisonResult, ImageComparison]],
        output_dir: Path,
        start_time: Optional[datetime] = None
    ) -> Dict[str, Path]:
        """
        Generate HTML report for comparison results.
        
        Args:
            comparisons: List of comparison results
            output_dir: Directory to save report
            start_time: Optional start time of comparison process
            
        Returns:
            Dictionary with paths to generated files
        """
        logger.info("Generating comparison report...")
        
        # Ensure output directory exists
        output_dir.mkdir(parents=True, exist_ok=True)
        
        # Convert ComparisonResult to ImageComparison if needed
        image_comparisons = []
        for comp in comparisons:
            if isinstance(comp, ComparisonResult):
                # Convert to ImageComparison
                image_comp = ImageComparison(
                    original_url="",  # These will be filled by the caller
                    new_url="",
                    is_similar=comp.is_similar,
                    similarity=comp.similarity,
                    diff_path=str(comp.diff_path) if comp.diff_path else None,
                    original_size=comp.original_size,
                    new_size=comp.new_size,
                    error=None,
                    metadata=comp.metadata
                )
                image_comparisons.append(image_comp)
            else:
                image_comparisons.append(comp)
        
        # Create summary
        start_time = start_time or datetime.now()
        summary = self._create_summary(image_comparisons, start_time)
        
        # Save comparison data
        json_path = self._save_comparison_data(image_comparisons, summary, output_dir)
        
        # Generate HTML report
        template = self._get_template('report')
        html_content = template.render(
            summary=summary,
            comparisons=image_comparisons
        )
        
        html_path = output_dir / 'report.html'
        with open(html_path, 'w') as f:
            f.write(html_content)
        
        logger.info(f"Generated report: {html_path}")
        
        return {
            'html': html_path,
            'json': json_path
        } 