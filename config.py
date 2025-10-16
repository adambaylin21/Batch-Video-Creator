import os

# Flask Configuration
SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-key-123'
DEBUG = os.environ.get('FLASK_DEBUG', 'True').lower() == 'true'

# Video Processing Configuration
DEFAULT_VIDEO_COUNT = 5
DEFAULT_VIDEO_DURATION = 10  # seconds - target duration for each video segment
DEFAULT_OUTPUT_COUNT = 1
MAX_VIDEO_COUNT = 20
MAX_OUTPUT_COUNT = 10

# File Paths
TEMP_FOLDER = 'temp'
OUTPUT_FOLDER = 'outputs'
VIDEO_CACHE_FOLDER = os.path.join('temp', 'video_cache')
ALLOWED_EXTENSIONS = {'mp4'}
ALLOWED_AUDIO_EXTENSIONS = {'mp3', 'ogg', 'wav'}

# Video Processing Optimization
VIDEO_CODEC = 'libx264'
VIDEO_PRESET = 'veryfast'  # Encoding preset for faster processing (changed from 'fast')
TARGET_FPS = 30  # Target FPS for all videos
TARGET_HEIGHT = 720
TARGET_WIDTH = None  # None to maintain aspect ratio
VIDEO_RESIZE_MODE = 'fit'  # Options: 'fit' (maintain aspect ratio), 'stretch' (force exact dimensions), 'crop' (crop to fit)
MAX_WORKERS = min(12, (os.cpu_count() or 1) + 4)  # Increased thread pool size for better CPU utilization
TRANSITION_DURATION = 0.3  # Duration of video transitions in seconds
ENABLE_CACHING = True  # Enable video caching for faster processing
CLEANUP_CACHE_DAYS = 7  # Clean up cache files older than this many days

# Video Quality Settings
VIDEO_BITRATE = '2500k'  # Increased bitrate for better quality at same processing speed
VIDEO_QUALITY = 'medium'  # Options: 'low', 'medium', 'high'
CRF_VALUE = 25  # Slightly higher CRF for faster encoding (25 instead of 23)

# Performance Optimization Settings
FAST_ENCODING_MODE = True  # Enable fast encoding optimizations
MEMORY_EFFICIENT_MODE = True  # Enable memory-efficient processing
SMART_GPU_DETECTION = True  # Enable smart GPU detection for integrated graphics
OPTIMIZED_THREADING = True  # Enable optimized threading for video processing
PREPROCESS_VIDEOS = True  # Enable video preprocessing for faster merging

# GPU Acceleration Settings
ENABLE_GPU_ACCELERATION = True  # Enable/disable GPU acceleration
GPU_CODEC = 'h264_nvenc'  # GPU-based codec for NVIDIA
FALLBACK_CPU_CODEC = 'libx264'  # Fallback to CPU-based codec when GPU not available
GPU_ENCODING_PRESET = 'fast'  # Encoding preset for GPU
GPU_RATE_CONTROL = 'cbr'  # Rate control method for GPU
GPU_BITRATE = '2000k'  # Target bitrate for GPU encoding

# Performance Optimization Settings
MAX_WORKERS = min(16, (os.cpu_count() or 1) + 4)  # Increased thread pool size
FFMPEG_BUFFER_SIZE = '2M'  # Buffer size for FFmpeg processing

# Quality Profiles for performance/quality balance
QUALITY_PROFILES = {
    'fastest': {
        'preset': 'ultrafast',
        'crf': 30,
        'height': 480,
        'fps': 24,
        'bitrate': '1500k'
    },
    'balanced': {
        'preset': 'veryfast',
        'crf': 26,
        'height': 720,
        'fps': 30,
        'bitrate': '2000k'
    },
    'quality': {
        'preset': 'faster',  # Changed from 'fast' to 'faster' for better performance
        'crf': 24,
        'height': 1080,
        'fps': 30,
        'bitrate': '3000k'
    },
    'performance': {
        'preset': 'veryfast',
        'crf': 25,
        'height': 720,
        'fps': 30,
        'bitrate': '2500k'
    }
}

# Performance-specific settings
PERFORMANCE_SETTINGS = {
    'max_concurrent_tasks': min(8, os.cpu_count() or 4),  # Limit concurrent tasks
    'memory_limit_mb': 4096,  # Memory limit per video processing task
    'temp_cleanup_interval': 10,  # Clean up temp files every 10 processes
    'chunk_size': 1024 * 1024,  # File I/O chunk size (1MB)
    'preview_frame_count': 10,  # Number of frames to extract for preview
}

# GPU Optimization Settings
GPU_OPTIMIZATION = {
    'prefer_integrated': True,  # Prefer integrated graphics for better compatibility
    'memory_fraction': 0.7,  # Use 70% of available GPU memory
    'enable_hardware_scaling': True,  # Enable hardware-based scaling
    'smart_fallback': True,  # Smart fallback to CPU if GPU is overloaded
}