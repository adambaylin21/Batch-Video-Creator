from PIL import Image
import logging
import os
import uuid
import hashlib
import shutil
import concurrent.futures
import time
from datetime import datetime, timedelta
from moviepy.editor import VideoFileClip, concatenate_videoclips, vfx
from moviepy.video.io.ffmpeg_tools import ffmpeg_extract_subclip
from werkzeug.utils import secure_filename
from config import *

# Patch for Pillow compatibility with MoviePy
try:
    if not hasattr(Image, 'ANTIALIAS'):
        Image.ANTIALIAS = Image.Resampling.LANCZOS
    logging.info("Applied PIL ANTIALIAS patch to LANCZOS")
except ImportError:
    logging.warning("PIL not available, skipping ANTIALIAS patch")
except Exception as e:
    logging.warning(f"Failed to apply PIL patch: {e}")

ALLOWED_EXTENSIONS = {'mp4'}

# Create cache folder if it doesn't exist
os.makedirs(VIDEO_CACHE_FOLDER, exist_ok=True)

# Enhanced GPU acceleration check with smart detection
def is_gpu_acceleration_available():
    """Check if GPU acceleration is available with smart detection for integrated graphics."""
    if not ENABLE_GPU_ACCELERATION:
        return False
    
    try:
        import subprocess
        import shutil
        import tempfile
        import os
        import platform
        
        # Check if ffmpeg is available
        ffmpeg_path = shutil.which('ffmpeg')
        if not ffmpeg_path:
            logging.info("FFmpeg not found in PATH")
            return False
        
        logging.info(f"FFmpeg found at: {ffmpeg_path}")
        
        # Run ffmpeg to check for GPU encoders
        result = subprocess.run([ffmpeg_path, '-encoders'], capture_output=True, text=True)
        if result.returncode != 0:
            logging.warning(f"FFmpeg command failed with return code: {result.returncode}")
            return False
        
        # Check for available GPU encoders with priority order
        gpu_codecs = [
            'h264_nvenc',    # NVIDIA (highest priority)
            'h264_amf',      # AMD
            'h264_qsv',      # Intel Quick Sync
            'h264_videotoolbox'  # Apple
        ]
        
        selected_codec = None
        for codec in gpu_codecs:
            if codec in result.stdout:
                selected_codec = codec
                logging.info(f"Found GPU codec: {codec}")
                break
        
        if not selected_codec:
            logging.info("No GPU encoders found")
            return False
        
        # Smart detection for integrated graphics
        system = platform.system().lower()
        if SMART_GPU_DETECTION and system in ['windows', 'linux', 'darwin']:
            try:
                # Check for integrated graphics indicators
                if system == 'windows':
                    # Check for Intel integrated graphics on Windows
                    gpu_check = subprocess.run(['wmic', 'path', 'win32_VideoController', 'get', 'name'],
                                            capture_output=True, text=True, timeout=5)
                    if 'intel' in gpu_check.stdout.lower() and 'integrated' in gpu_check.stdout.lower():
                        logging.info("Detected Intel integrated graphics, optimizing for GPU acceleration")
                        return True
                elif system == 'linux':
                    # Check for Intel integrated graphics on Linux
                    if os.path.exists('/sys/class/drm'):
                        drm_devices = os.listdir('/sys/class/drm')
                        for device in drm_devices:
                            if 'card' in device and os.path.exists(f'/sys/class/drm/{device}/device'):
                                try:
                                    with open(f'/sys/class/drm/{device}/device/uevent', 'r') as f:
                                        uevent = f.read()
                                        if 'intel' in uevent.lower():
                                            logging.info("Detected Intel integrated graphics on Linux")
                                            return True
                                except:
                                    continue
                elif system == 'darwin':
                    # Check for Intel integrated graphics on macOS
                    gpu_check = subprocess.run(['system_profiler', 'SPDisplaysDataType'],
                                            capture_output=True, text=True, timeout=5)
                    if 'intel' in gpu_check.stdout.lower() and 'integrated' in gpu_check.stdout.lower():
                        logging.info("Detected Intel integrated graphics on macOS")
                        return True
            except Exception as e:
                logging.debug(f"GPU detection check failed: {e}")
        
        # Test if GPU encoding actually works with optimized parameters
        logging.info(f"Testing GPU encoding with {selected_codec}...")
        with tempfile.NamedTemporaryFile(suffix='.mp4', delete=False) as temp_file:
            temp_path = temp_file.name
        
        try:
            # Create an optimized test video using GPU encoding
            test_cmd = [
                ffmpeg_path,
                '-f', 'lavfi',
                '-i', 'testsrc=duration=1:size=320x240:rate=1',
                '-c:v', selected_codec,
                '-preset', 'p4' if 'nvenc' in selected_codec else GPU_ENCODING_PRESET,
                '-b:v', '500k',
                '-y',  # Overwrite output file if it exists
                temp_path
            ]
            
            test_result = subprocess.run(test_cmd, capture_output=True, text=True, timeout=10)
            
            # Clean up temp file
            try:
                os.unlink(temp_path)
            except:
                pass
            
            if test_result.returncode == 0:
                logging.info(f"GPU encoding test successful with {selected_codec}")
                # Update global GPU codec if different
                global GPU_CODEC
                GPU_CODEC = selected_codec
                return True
            else:
                logging.warning(f"GPU encoding test failed with return code: {test_result.returncode}")
                logging.warning(f"GPU encoding test stderr: {test_result.stderr}")
                return False
                
        except subprocess.TimeoutExpired:
            logging.warning("GPU encoding test timed out")
            try:
                os.unlink(temp_path)
            except:
                pass
            return False
        except Exception as test_error:
            logging.warning(f"Error during GPU encoding test: {test_error}")
            # Clean up temp file if it exists
            try:
                os.unlink(temp_path)
            except:
                pass
            return False
            
    except Exception as e:
        logging.warning(f"Error checking GPU acceleration availability: {e}")
        return False

# Cache cleanup function with performance optimizations
def cleanup_old_cache_files():
    """Remove cache files older than CLEANUP_CACHE_DAYS with enhanced cleanup."""
    if not ENABLE_CACHING:
        return
        
    try:
        now = time.time()
        cutoff_time = now - (CLEANUP_CACHE_DAYS * 86400)  # 86400 seconds = 1 day
        
        # Get all cache files with their stats for efficient processing
        cache_files = []
        for filename in os.listdir(VIDEO_CACHE_FOLDER):
            file_path = os.path.join(VIDEO_CACHE_FOLDER, filename)
            if os.path.isfile(file_path):
                try:
                    file_stat = os.stat(file_path)
                    cache_files.append((file_path, filename, file_stat.st_mtime, file_stat.st_size))
                except OSError:
                    continue
        
        # Sort files by modification time for efficient cleanup
        cache_files.sort(key=lambda x: x[2])
        
        # Remove old files and track cleanup statistics
        removed_count = 0
        freed_space = 0
        
        for file_path, filename, file_mtime, file_size in cache_files:
            if file_mtime < cutoff_time:
                try:
                    os.remove(file_path)
                    removed_count += 1
                    freed_space += file_size
                    logging.debug(f"Removed old cache file: {filename} ({file_size} bytes)")
                except OSError as e:
                    logging.warning(f"Failed to remove cache file {filename}: {e}")
        
        if removed_count > 0:
            logging.info(f"Cache cleanup completed: removed {removed_count} files, freed {freed_space / (1024*1024):.2f} MB")
            
    except Exception as e:
        logging.warning(f"Error cleaning up cache files: {e}")

def get_cache_size():
    """Get current cache size in bytes."""
    if not os.path.exists(VIDEO_CACHE_FOLDER):
        return 0
    
    total_size = 0
    try:
        for filename in os.listdir(VIDEO_CACHE_FOLDER):
            file_path = os.path.join(VIDEO_CACHE_FOLDER, filename)
            if os.path.isfile(file_path):
                total_size += os.path.getsize(file_path)
    except Exception as e:
        logging.warning(f"Error calculating cache size: {e}")
    
    return total_size

def smart_cache_cleanup():
    """Smart cache cleanup based on available disk space and cache size."""
    if not ENABLE_CACHING:
        return
    
    try:
        import shutil
        cache_size = get_cache_size()
        cache_limit_mb = PERFORMANCE_SETTINGS.get('memory_limit_mb', 4096)
        cache_limit_bytes = cache_limit_mb * 1024 * 1024
        
        # Check if cache exceeds limit
        if cache_size > cache_limit_bytes:
            logging.info(f"Cache size ({cache_size / (1024*1024):.2f} MB) exceeds limit ({cache_limit_mb} MB), performing smart cleanup")
            
            # Get all cache files with their stats
            cache_files = []
            for filename in os.listdir(VIDEO_CACHE_FOLDER):
                file_path = os.path.join(VIDEO_CACHE_FOLDER, filename)
                if os.path.isfile(file_path):
                    try:
                        file_stat = os.stat(file_path)
                        cache_files.append((file_path, filename, file_stat.st_mtime, file_stat.st_size))
                    except OSError:
                        continue
            
            # Sort by last access time (oldest first)
            cache_files.sort(key=lambda x: x[2])
            
            # Remove oldest files until under limit
            removed_count = 0
            freed_space = 0
            
            for file_path, filename, file_mtime, file_size in cache_files:
                if cache_size <= cache_limit_bytes * 0.8:  # Leave 20% buffer
                    break
                
                try:
                    os.remove(file_path)
                    cache_size -= file_size
                    removed_count += 1
                    freed_space += file_size
                    logging.debug(f"Smart cleanup removed: {filename}")
                except OSError as e:
                    logging.warning(f"Failed to remove cache file {filename}: {e}")
            
            if removed_count > 0:
                logging.info(f"Smart cache cleanup completed: removed {removed_count} files, freed {freed_space / (1024*1024):.2f} MB")
    
    except Exception as e:
        logging.warning(f"Error during smart cache cleanup: {e}")

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_video_hash(file_path, trim_info=None):
    """Generate a hash for a video file based on its path and trim info."""
    hash_input = file_path
    if trim_info:
        hash_input += f"_{trim_info.get('start', 0)}_{trim_info.get('end', 'full')}"
    
    return hashlib.md5(hash_input.encode()).hexdigest()

def get_cache_path(file_hash):
    """Get the cache file path for a given hash."""
    return os.path.join(VIDEO_CACHE_FOLDER, f"{file_hash}.mp4")

def is_video_cached(file_hash):
    """Check if a video is already cached."""
    if not ENABLE_CACHING:
        return False
    cache_path = get_cache_path(file_hash)
    return os.path.exists(cache_path)

def validate_video(file_path):
    """Validate video file and return metadata."""
    try:
        with VideoFileClip(file_path) as clip:
            if clip.fps == 0 or clip.size[0] == 0 or clip.duration == 0:
                return None
            
            return {
                'fps': clip.fps,
                'size': clip.size,
                'duration': clip.duration
            }
    except Exception as e:
        logging.warning(f"Failed to validate video {file_path}: {e}")
        return None

def normalize_video(input_path, output_path, trim_info=None):
    """ULTRA-fast normalize video to standard format, fps, and resolution with maximum performance optimizations."""
    import threading
    import gc
    import time
    thread_id = threading.get_ident()
    filename = os.path.basename(input_path)
    start_time = time.time()
    logging.info(f"🚀 Thread {thread_id}: Starting ULTRA-fast normalization of {filename}")
    
    try:
        # Check if input file exists
        if not os.path.exists(input_path):
            logging.error(f"Thread {thread_id}: Input file does not exist: {input_path}")
            return False
        
        # Ensure output directory exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        
        # Check if input file is a valid video
        try:
            with VideoFileClip(input_path) as clip:
                if clip.duration <= 0:
                    logging.error(f"Thread {thread_id}: Video has invalid duration: {clip.duration}")
                    return False
                
                # Apply trim if specified
                if trim_info:
                    start = float(trim_info.get('start', 0))
                    end = float(trim_info.get('end')) if trim_info.get('end') else clip.duration
                    if start >= end:
                        logging.error(f"Thread {thread_id}: Invalid trim times: start ({start}) >= end ({end})")
                        return False
                    clip = clip.subclip(start, end)
                
                # Performance optimization: Skip FPS normalization if already close to target
                if abs(clip.fps - TARGET_FPS) > 1:
                    logging.info(f"Thread {thread_id}: Normalizing FPS from {clip.fps} to {TARGET_FPS}")
                    clip = clip.set_fps(TARGET_FPS)
                
                # Always normalize resolution to ensure consistent video sizes
                current_height = clip.size[1]
                current_width = clip.size[0]
                logging.info(f"Thread {thread_id}: Original video resolution: {current_width}x{current_height}")
                logging.info(f"Thread {thread_id}: Video resize mode: {VIDEO_RESIZE_MODE}")
                
                # Determine target dimensions
                if TARGET_WIDTH:
                    target_width = TARGET_WIDTH
                    target_height = TARGET_HEIGHT
                else:
                    # If no target width specified, use target height and calculate width
                    target_height = TARGET_HEIGHT
                    aspect_ratio = current_width / current_height
                    target_width = int(TARGET_HEIGHT * aspect_ratio)
                
                # Ensure dimensions are divisible by 2 (required for H.264 encoding)
                target_width = target_width - (target_width % 2)
                target_height = target_height - (target_height % 2)
                
                logging.info(f"Thread {thread_id}: Target dimensions (adjusted for H.264): {target_width}x{target_height}")
                
                # Apply resize based on the selected mode
                if VIDEO_RESIZE_MODE == 'stretch':
                    # Force exact dimensions (may distort aspect ratio)
                    logging.info(f"Thread {thread_id}: Stretching video to {target_width}x{target_height}")
                    clip = clip.resize((target_width, target_height))
                elif VIDEO_RESIZE_MODE == 'crop':
                    # Crop to fit within target dimensions while maintaining aspect ratio
                    logging.info(f"Thread {thread_id}: Cropping video to fit {target_width}x{target_height}")
                    # First resize to cover the target area
                    clip = clip.resize(height=target_height)
                    # Then crop if width exceeds target
                    if clip.size[0] > target_width:
                        x_center = clip.size[0] / 2
                        x1 = x_center - target_width / 2
                        x2 = x_center + target_width / 2
                        clip = clip.crop(x1=x1, x2=x2)
                    # Ensure final dimensions
                    if clip.size[0] < target_width:
                        clip = clip.resize((target_width, target_height))
                else:  # 'fit' mode (default)
                    # Fit within target dimensions while maintaining aspect ratio
                    logging.info(f"Thread {thread_id}: Fitting video within {target_width}x{target_height}")
                    clip = clip.resize(height=target_height)
                    # After resizing by height, check if width needs adjustment
                    if clip.size[0] % 2 != 0:
                        # Adjust width to be divisible by 2
                        new_width = clip.size[0] - (clip.size[0] % 2)
                        clip = clip.resize((new_width, target_height))
                
                new_size = clip.size
                logging.info(f"Thread {thread_id}: Final video size: {new_size[0]}x{new_size[1]}")
                
                # Apply ULTRA-FAST video quality settings for short clips
                # For short clips (2-10 seconds), prioritize speed over quality
                clip_duration = clip.duration
                
                # Ultra-fast settings for short clips
                if clip_duration <= 10:  # Short clips - prioritize speed
                    bitrate = '1500k'  # Lower bitrate for faster encoding
                    crf = 28  # Higher CRF for faster encoding
                    preset = 'ultrafast'  # Fastest preset
                elif clip_duration <= 30:  # Medium clips - balanced
                    bitrate = '2000k'
                    crf = 26
                    preset = 'superfast'  # Very fast preset
                else:  # Long clips - normal optimization
                    if FAST_ENCODING_MODE and VIDEO_QUALITY == 'medium':
                        bitrate = PERFORMANCE_SETTINGS.get('bitrate', '2500k')
                        crf = 25
                    else:
                        bitrate = VIDEO_BITRATE
                        crf = CRF_VALUE
                    preset = 'veryfast' if FAST_ENCODING_MODE else VIDEO_PRESET
                
                # Override with user quality settings if specified
                if VIDEO_QUALITY == 'low':
                    crf = max(crf, 30)  # Ensure minimum quality for speed
                    bitrate = min(bitrate, '1500k')
                elif VIDEO_QUALITY == 'high':
                    crf = min(crf, 24)  # Ensure maximum quality
                    bitrate = max(bitrate, '3000k')
                
                # Determine codec based on GPU availability with smart detection
                use_gpu = is_gpu_acceleration_available()
                codec = GPU_CODEC if use_gpu else FALLBACK_CPU_CODEC
                
                # Set encoding parameters based on GPU availability with optimizations
                if use_gpu:
                    # GPU-specific parameters with performance optimizations
                    encoding_params = {
                        'codec': codec,
                        'preset': 'p4' if 'nvenc' in codec else GPU_ENCODING_PRESET,  # Faster preset for NVIDIA
                        'audio_codec': None,  # Disable audio processing
                        'bitrate': GPU_BITRATE,
                        'verbose': False,
                        'logger': None,
                        'threads': 1  # GPU encoding doesn't benefit from multiple threads
                    }
                    logging.info(f"Thread {thread_id}: Using optimized GPU acceleration with codec: {codec}")
                    
                    # Try GPU encoding first with fallback to CPU
                    try:
                        # Write normalized video with GPU parameters
                        logging.info(f"Thread {thread_id}: Writing normalized video to {output_path} using GPU")
                        clip.write_videofile(output_path, **encoding_params)
                        logging.info(f"Thread {thread_id}: Completed GPU normalization of {os.path.basename(input_path)}")
                        return True
                    except Exception as gpu_error:
                        logging.warning(f"Thread {thread_id}: GPU encoding failed: {str(gpu_error)}")
                        logging.info(f"Thread {thread_id}: Falling back to CPU encoding")
                        
                        # Close and reload the clip to ensure clean state
                        clip.close()
                        gc.collect()  # Force garbage collection
                        clip = VideoFileClip(input_path)
                        
                        # Re-apply trim if specified
                        if trim_info:
                            start = float(trim_info.get('start', 0))
                            end = float(trim_info.get('end')) if trim_info.get('end') else clip.duration
                            clip = clip.subclip(start, end)
                        
                        # Re-normalize FPS and resolution only if needed
                        if abs(clip.fps - TARGET_FPS) > 1:
                            clip = clip.set_fps(TARGET_FPS)
                        
                        current_height = clip.size[1]
                        if abs(current_height - TARGET_HEIGHT) > 50:
                            if TARGET_WIDTH:
                                clip = clip.resize((TARGET_WIDTH, TARGET_HEIGHT))
                            else:
                                clip = clip.resize(height=TARGET_HEIGHT)
                        
                        # Switch to CPU encoding
                        use_gpu = False
                
                # CPU encoding (either as primary choice or fallback) with optimizations
                if not use_gpu:
                    # Calculate optimal thread count based on video size and system resources
                    optimal_threads = min(MAX_WORKERS, PERFORMANCE_SETTINGS.get('max_concurrent_tasks', 8))
                    
                    # CPU-specific parameters with ULTRA-FAST optimizations
                    encoding_params = {
                        'codec': FALLBACK_CPU_CODEC,
                        'preset': preset,  # Use ultra-fast preset for short clips
                        'audio_codec': None,  # Disable audio processing
                        'bitrate': bitrate,
                        'verbose': False,
                        'logger': None,
                        'threads': optimal_threads,
                        'ffmpeg_params': [
                            '-tune', 'fastdecode',
                            '-movflags', '+faststart',  # Fast start for web playback
                            '-pix_fmt', 'yuv420p'  # Ensure compatibility
                        ]
                    }
                    logging.info(f"⚡ Thread {thread_id}: Using ULTRA-FAST CPU encoding with {optimal_threads} threads, preset: {preset}, codec: {FALLBACK_CPU_CODEC}")
                    
                    # Write normalized video with ULTRA-FAST CPU parameters
                    write_start = time.time()
                    logging.info(f"⚡ Thread {thread_id}: Writing ULTRA-FAST normalized video to {output_path}")
                    clip.write_videofile(output_path, **encoding_params)
                    write_time = time.time() - write_start
                    total_time = time.time() - start_time
                    logging.info(f"🎉 Thread {thread_id}: ✅ Completed ULTRA-FAST CPU normalization of {filename} in {total_time:.2f}s (write: {write_time:.2f}s)")
                    return True
        except Exception as clip_error:
            logging.error(f"Thread {thread_id}: Error processing video clip from {input_path}: {clip_error}")
            return False
    except Exception as e:
        total_time = time.time() - start_time
        logging.error(f"❌ Thread {thread_id}: Failed to normalize {filename} after {total_time:.2f}s: {e}")
        return False

def process_video_task(file_path, trim_info, output_dir):
    """Process a single video task with ULTRA-optimized caching and normalization for maximum parallel speed."""
    import threading
    import gc
    import time
    thread_id = threading.get_ident()
    start_time = time.time()
    filename = os.path.basename(file_path)
    logging.info(f"🚀 Thread {thread_id}: Starting ULTRA-optimized video processing: {filename}")
    
    try:
        # Check if input file exists
        if not os.path.exists(file_path):
            raise ValueError(f'Input file does not exist: {file_path}')
        
        # Ensure output directory exists
        os.makedirs(VIDEO_CACHE_FOLDER, exist_ok=True)
        
        # Perform smart cache cleanup periodically
        if MEMORY_EFFICIENT_MODE and thread_id % 5 == 0:
            smart_cache_cleanup()
        
        file_hash = get_video_hash(file_path, trim_info)
        cache_path = get_cache_path(file_hash)
        
        # Check if video is already cached with validation
        if is_video_cached(file_hash):
            # Validate cached file exists and has content
            if os.path.exists(cache_path) and os.path.getsize(cache_path) > 0:
                processing_time = time.time() - start_time
                logging.info(f"⚡ Thread {thread_id}: ✅ Used cached video for {filename} in {processing_time:.2f}s")
                return cache_path
            else:
                logging.warning(f"Thread {thread_id}: Cache file invalid, regenerating: {cache_path}")
        
        # Validate video with enhanced error handling
        metadata = validate_video(file_path)
        if not metadata:
            raise ValueError(f'Invalid video: {file_path}')
        
        # Log video metadata for debugging
        logging.info(f"Thread {thread_id}: Processing video: {file_path}, metadata: {metadata}")
        
        # Normalize video with enhanced fallback and memory management
        normalize_start = time.time()
        if normalize_video(file_path, cache_path, trim_info):
            normalize_time = time.time() - normalize_start
            # Verify the output file was created successfully
            if os.path.exists(cache_path) and os.path.getsize(cache_path) > 0:
                total_time = time.time() - start_time
                logging.info(f"⚡ Thread {thread_id}: ✅ Successfully normalized {filename} in {total_time:.2f}s (normalize: {normalize_time:.2f}s)")
                
                # Force garbage collection after successful processing
                if MEMORY_EFFICIENT_MODE:
                    gc.collect()
                
                return cache_path
            else:
                total_time = time.time() - start_time
                logging.warning(f"❌ Thread {thread_id}: Normalized video file is empty after {total_time:.2f}s: {cache_path}")
                # Fall back to using the original file
                return file_path
        else:
            total_time = time.time() - start_time
            logging.warning(f"❌ Thread {thread_id}: Failed to normalize {filename} after {total_time:.2f}s, using original file")
            # Fall back to using the original file
            return file_path
    except Exception as e:
        total_time = time.time() - start_time
        logging.error(f"❌ Thread {thread_id}: Error processing {filename} after {total_time:.2f}s: {e}")
        
        # Force garbage collection even on error
        if MEMORY_EFFICIENT_MODE:
            gc.collect()
        
        # Fall back to using the original file
        return file_path

def apply_video_transition(clip1, clip2, transition_duration=None):
    """Apply fade transition between two video clips."""
    # Use configured transition duration if not specified
    if transition_duration is None:
        transition_duration = TRANSITION_DURATION
    
    # Apply fade out to the end of clip1
    clip1 = clip1.crossfadeout(transition_duration)
    
    # Apply fade in to the beginning of clip2
    clip2 = clip2.crossfadein(transition_duration)
    
    return clip1, clip2

def validate_and_upload_videos(files, upload_folder):
    """
    Validate and upload multiple video files, return list of saved filenames.
    Raises ValueError on errors.
    """
    if len(files) > 10:
        raise ValueError('Too many files. Max 10.')
    
    uploaded_files = []
    for file in files:
        if file.filename == '':
            continue
        if not allowed_file(file.filename):
            raise ValueError(f'Invalid file type: {file.filename}. Only MP4 allowed.')
        
        # Check size
        file_content = file.read()
        if len(file_content) > 200 * 1024 * 1024:  # 200MB
            raise ValueError(f'File too large: {file.filename}')
        
        file.seek(0)  # Reset for saving
        
        unique_filename = secure_filename(f"{uuid.uuid4()}.mp4")
        file_path = os.path.join(upload_folder, unique_filename)
        file.save(file_path)
        uploaded_files.append(unique_filename)
    
    if not uploaded_files:
        raise ValueError('No valid files uploaded.')
    
    return uploaded_files

def merge_videos_with_trims(files, trims, upload_folder, output_folder):
    """
    Merge videos with trims and resize, return output_path.
    Uses optimized processing with caching, parallel execution, and memory management.
    Raises ValueError or Exception on errors.
    """
    import gc
    processed_clips = []
    failed_files = []
    
    try:
        # Ensure output folder exists
        os.makedirs(output_folder, exist_ok=True)
        
        # Calculate optimal worker count - prioritize parallel processing for small clips
        # For video trimming/processing, we want maximum parallelism
        min_workers = max(len(files), 4)  # At least as many workers as files, minimum 4
        max_workers = max(
            PERFORMANCE_SETTINGS.get('max_concurrent_tasks', 8),
            MAX_WORKERS,
            os.cpu_count() or 4,
            8  # Minimum 8 workers for good parallelism
        )
        
        # Use the higher of file count or system capacity for maximum speed
        optimal_workers = max(min_workers, max_workers)
        
        # Cap at reasonable limit to avoid system overload
        optimal_workers = min(optimal_workers, 16)
        
        logging.info(f"Starting ULTRA-optimized parallel processing with {optimal_workers} workers for {len(files)} files")
        logging.info(f"Target: Process all {len(files)} videos simultaneously for maximum speed")
        
        # Process videos in parallel with optimized thread pool
        with concurrent.futures.ThreadPoolExecutor(max_workers=optimal_workers) as executor:
            futures = []
            
            for filename in files:
                if filename not in trims:
                    logging.warning(f'No trim data for {filename}, skipping')
                    failed_files.append(filename)
                    continue
                
                trim = trims[filename]
                file_path = os.path.join(upload_folder, filename)
                
                if not os.path.exists(file_path):
                    logging.warning(f'File not found: {filename}, skipping')
                    failed_files.append(filename)
                    continue
                
                # Submit video processing task
                logging.info(f"Submitting video task for processing: {filename}")
                future = executor.submit(process_video_task, file_path, trim, output_folder)
                futures.append((future, filename))
            
            logging.info(f"Submitted {len(futures)} tasks for optimized parallel processing")
            
            # Collect processed video paths with enhanced parallel completion tracking
            completed_count = 0
            # Create a dictionary to map futures to filenames for efficient lookup
            future_to_filename = {future: filename for future, filename in futures}
            
            # Extract just the futures for as_completed
            future_objects = [future for future, filename in futures]
            
            for future in concurrent.futures.as_completed(future_objects):
                filename = future_to_filename[future]
                completed_count += 1
                
                try:
                    logging.info(f"Completing task {completed_count}/{len(future_objects)}: {filename}")
                    processed_path = future.result()
                    if processed_path and os.path.exists(processed_path):
                        processed_clips.append(processed_path)
                        logging.info(f"✅ Successfully processed video: {filename}")
                        
                        # Force garbage collection more frequently for better memory management
                        if MEMORY_EFFICIENT_MODE and completed_count % 2 == 0:
                            gc.collect()
                    else:
                        logging.warning(f"❌ Failed to process video {filename}, result path is invalid")
                        failed_files.append(filename)
                except Exception as e:
                    logging.error(f"❌ Error processing video {filename}: {e}")
                    failed_files.append(filename)
            
            logging.info(f"🎉 Parallel processing completed: {len(processed_clips)} successful, {len(failed_files)} failed")
        
        # Check if we have any valid clips
        if not processed_clips:
            raise ValueError('No valid clips to merge. All videos failed to process.')
        
        # Log warning if some files failed
        if failed_files:
            logging.warning(f"Failed to process {len(failed_files)} files: {failed_files}")
        
        # Load processed clips and apply transitions
        clips = []
        for i, clip_path in enumerate(processed_clips):
            try:
                clip = VideoFileClip(clip_path)
                logging.info(f"Loaded clip {i+1}/{len(processed_clips)}: {clip_path}, size: {clip.size}, duration: {clip.duration}")
                
                # Apply transitions between clips (except for the first clip)
                if i > 0 and clips:
                    prev_clip = clips[-1]
                    prev_clip, clip = apply_video_transition(prev_clip, clip)
                    clips[-1] = prev_clip
                
                clips.append(clip)
            except Exception as e:
                logging.error(f"Error loading processed clip {clip_path}: {e}")
                # Close all previously opened clips
                for c in clips:
                    try:
                        c.close()
                    except:
                        pass
                # Skip this clip and continue with others
                logging.warning(f"Skipping problematic clip: {clip_path}")
        
        if not clips:
            raise ValueError('No valid clips to merge after loading')
        
        # Ensure all clips have the same dimensions before concatenation
        try:
            logging.info("Ensuring all clips have consistent dimensions before concatenation")
            
            # Find the target dimensions (use the first clip as reference)
            if clips:
                target_width = clips[0].size[0]
                target_height = clips[0].size[1]
                
                # Ensure dimensions are divisible by 2
                target_width = target_width - (target_width % 2)
                target_height = target_height - (target_height % 2)
                
                logging.info(f"Target dimensions for concatenation: {target_width}x{target_height}")
                
                # Resize all clips to match target dimensions
                for i, clip in enumerate(clips):
                    if clip.size[0] != target_width or clip.size[1] != target_height:
                        logging.info(f"Resizing clip {i+1} from {clip.size[0]}x{clip.size[1]} to {target_width}x{target_height}")
                        clips[i] = clip.resize((target_width, target_height))
            
            logging.info("Starting final video concatenation with optimized parameters")
            final_clip = concatenate_videoclips(clips, method="compose")
            output_filename = 'merged.mp4'
            output_path = os.path.join(output_folder, output_filename)
            
            # Apply optimized video quality settings
            if FAST_ENCODING_MODE and VIDEO_QUALITY == 'medium':
                bitrate = PERFORMANCE_SETTINGS.get('bitrate', '2500k')
                crf = 25
            else:
                bitrate = VIDEO_BITRATE
                crf = CRF_VALUE
            
            # Adjust quality based on settings with performance focus
            if VIDEO_QUALITY == 'low':
                crf = 30  # Higher CRF = lower quality, smaller file
                bitrate = '1500k'
            elif VIDEO_QUALITY == 'high':
                crf = 24  # Lower CRF = higher quality, larger file
                bitrate = '3000k'
            
            # Determine codec based on GPU availability with smart detection
            use_gpu = is_gpu_acceleration_available()
            codec = GPU_CODEC if use_gpu else FALLBACK_CPU_CODEC
            
            # Set encoding parameters based on GPU availability with optimizations
            if use_gpu:
                # GPU-specific parameters with performance optimizations
                encoding_params = {
                    'codec': codec,
                    'preset': 'p4' if 'nvenc' in codec else GPU_ENCODING_PRESET,  # Faster preset for NVIDIA
                    'audio_codec': None,  # Skip audio processing
                    'bitrate': GPU_BITRATE,
                    'verbose': False,
                    'logger': None,
                    'threads': 1  # GPU encoding doesn't benefit from multiple threads
                }
                logging.info(f"Using optimized GPU acceleration for final merge with codec: {codec}")
                
                # Try GPU encoding first with fallback to CPU
                try:
                    # Write final video with GPU parameters
                    final_clip.write_videofile(output_path, **encoding_params)
                    logging.info(f"Successfully merged videos using optimized GPU acceleration")
                except Exception as gpu_error:
                    logging.warning(f"GPU encoding failed for final merge: {str(gpu_error)}")
                    logging.info("Falling back to CPU encoding for final merge")
                    
                    # Switch to CPU encoding
                    use_gpu = False
            
            # CPU encoding (either as primary choice or fallback) with optimizations
            if not use_gpu:
                # Calculate optimal thread count for final merge
                optimal_threads = min(
                    PERFORMANCE_SETTINGS.get('max_concurrent_tasks', 8),
                    MAX_WORKERS,
                    os.cpu_count() or 4
                )
                
                # CPU-specific parameters with performance optimizations
                encoding_params = {
                    'codec': FALLBACK_CPU_CODEC,
                    'preset': 'veryfast' if FAST_ENCODING_MODE else VIDEO_PRESET,
                    'audio_codec': None,  # Skip audio processing
                    'bitrate': bitrate,
                    'verbose': False,
                    'logger': None,
                    'threads': optimal_threads,
                    'ffmpeg_params': ['-tune', 'fastdecode'] if FAST_ENCODING_MODE else []
                }
                logging.info(f"Using optimized CPU encoding for final merge with {optimal_threads} threads and codec: {FALLBACK_CPU_CODEC}")
                
                # Write final video with CPU parameters
                final_clip.write_videofile(output_path, **encoding_params)
                logging.info(f"Successfully merged videos using optimized CPU encoding")
            
            # Close clips to free memory with enhanced cleanup
            logging.info("Performing enhanced memory cleanup after successful merge")
            for clip in clips:
                try:
                    clip.close()
                except Exception as cleanup_error:
                    logging.warning(f"Error closing clip during cleanup: {cleanup_error}")
            
            try:
                final_clip.close()
            except Exception as cleanup_error:
                logging.warning(f"Error closing final clip during cleanup: {cleanup_error}")
            
            # Force garbage collection to free memory
            if MEMORY_EFFICIENT_MODE:
                gc.collect()
            
            return output_path
        except Exception as e:
            # Enhanced error cleanup
            logging.error(f"Error during video merging: {e}")
            logging.info("Performing emergency cleanup of all clips")
            
            # Close all clips on error
            for clip in clips:
                try:
                    clip.close()
                except Exception as cleanup_error:
                    logging.warning(f"Error closing clip during error cleanup: {cleanup_error}")
            
            if 'final_clip' in locals():
                try:
                    final_clip.close()
                except Exception as cleanup_error:
                    logging.warning(f"Error closing final clip during error cleanup: {cleanup_error}")
            
            # Force garbage collection even on error
            gc.collect()
            
            raise ValueError(f'Failed to merge clips: {e}')
            
    except Exception as e:
        # Clean up processed clips on error
        for clip_path in processed_clips:
            try:
                if os.path.exists(clip_path) and clip_path != file_path:
                    os.remove(clip_path)
            except Exception as cleanup_error:
                logging.warning(f"Error cleaning up processed clip {clip_path}: {cleanup_error}")
        raise
    finally:
        # Clean up input files
        for filename in files:
            input_path = os.path.join(upload_folder, filename)
            if os.path.exists(input_path):
                try:
                    os.remove(input_path)
                except Exception as cleanup_error:
                    logging.warning(f"Error cleaning up input file {input_path}: {cleanup_error}")