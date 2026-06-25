"""
Configuration settings for the image comparison tool (public demo).
"""
from pathlib import Path
from typing import Dict, Any

CONFIG: Dict[str, Any] = {
    'request': {
        'timeout': 30,
        'max_retries': 3,
        'pause_between_requests': 0,
        'webp_enabled': True,
        'invalidate_cache': True,
        'verify_ssl': True,
        'request_cloud_urls': False,
        'original_cloud_domain': 'origin.demo-cdn.local',
        'blocked_domains': ['blocked.example'],
        'trusted_image_domains': ['imgur.com', 'cloudinary.com', 'picsum.photos'],
        'comparison': {
            'host': 'processor.demo-cdn.local',
            'headers': {
                'x-demo-channel': 'baseline',
            },
        },
        'headers': {
            'webp': {'Accept': 'image/webp,image/*;q=0.8,*/*;q=0.5'},
            'jpeg': {'Accept': 'image/jpeg,image/*;q=0.8,*/*;q=0.5'},
        },
    },
    'image_comparison': {
        'similarity_threshold': 98.0,
        'tolerance': 15,
        'save_diffs': True,
        'diff_format': 'PNG',
    },
    'parallel_processing': {
        'max_workers': 4,
        'batch_size': 8,
        'download_workers': 2,
        'comparison_workers': 2,
        'progress_save_interval': 10,
    },
    'headers': {
        'webp_accept': {'Accept': 'image/webp,image/*;q=0.8,*/*;q=0.5'},
        'jpeg_accept': {'Accept': 'image/jpeg,image/*;q=0.8,*/*;q=0.5'},
        'modified_headers': {'User-Agent': 'Image-URL-Compare-Demo/1.0'},
        'original_headers': {},
        'comparison_headers': {},
    },
    'output': {
        'reports_dir': Path('reports'),
        'diffs_dir': Path('reports/diffs'),
        'progress_file': Path('reports/progress.json'),
    },
    'logging': {
        'level': 'INFO',
        'format': '%(asctime)s - %(levelname)s - %(message)s',
        'file': 'comparison.log',
        'max_size': 10 * 1024 * 1024,
        'backup_count': 3,
    },
}


def update_config(args: Any) -> Dict[str, Any]:
    import copy
    config = copy.deepcopy(CONFIG)
    if getattr(args, 'original_host', None):
        config['request']['original_cloud_domain'] = args.original_host
        config['request']['request_cloud_urls'] = True
    if getattr(args, 'comparison_host', None):
        config['request']['comparison']['host'] = args.comparison_host
    if getattr(args, 'cloud_channel', None):
        config['request']['comparison']['headers']['x-demo-channel'] = args.cloud_channel
    if getattr(args, 'header', None):
        for header in args.header:
            if ':' in header:
                key, value = header.split(':', 1)
                config['headers']['modified_headers'][key.strip()] = value.strip()
    if getattr(args, 'threshold', None) is not None:
        config['image_comparison']['similarity_threshold'] = args.threshold
    if getattr(args, 'max_workers', None) is not None:
        config['parallel_processing']['max_workers'] = args.max_workers
    if getattr(args, 'batch_size', None) is not None:
        config['parallel_processing']['batch_size'] = args.batch_size
    if getattr(args, 'output', None):
        output_dir = Path(args.output)
        config['output']['reports_dir'] = output_dir
        config['output']['diffs_dir'] = output_dir / 'diffs'
        config['output']['progress_file'] = output_dir / 'progress.json'
    if getattr(args, 'debug', None):
        config['logging']['level'] = 'DEBUG'
    return config
