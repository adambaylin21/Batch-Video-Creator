from flask import Flask, request, jsonify, send_file, render_template
from flask_cors import CORS
import os
import uuid
import threading
import time
from colorama import Fore, Style
import sys
import logging
from werkzeug.utils import secure_filename
from video_processor import VideoProcessor
from config import *

import platform
os_name = platform.system()
import webbrowser
import threading


# Import cache cleanup function
from merge_videos import cleanup_old_cache_files

# Add parent directory to path to import merge_videos and merge_video_audio
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from merge_videos import merge_videos_with_trims
from merge_video_audio import process_video_audio, start_processing_thread

def resource_path(relative_path):
    """ Get absolute path to resource, works for dev and for PyInstaller """
    try:
        # PyInstaller creates a temp folder and stores path in _MEIPASS
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")

    return os.path.join(base_path, relative_path)

app = Flask(__name__, template_folder=resource_path('templates'), static_folder=resource_path('static'))
CORS(app)

app.config['SECRET_KEY'] = SECRET_KEY
app.config['DEBUG'] = DEBUG

# Initialize video processor
video_processor = VideoProcessor(TEMP_FOLDER, OUTPUT_FOLDER)

# Store batch status
batch_status = {}

# Clean up old cache files on startup
if ENABLE_CACHING:
    logging.info("Cleaning up old cache files...")
    cleanup_old_cache_files()
    logging.info("Cache cleanup completed")

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/scan-folder', methods=['POST'])
def scan_folder():
    """Video scanning endpoint - now uses optimized scanning by default"""
    try:
        data = request.get_json()
        if not data or 'folder_path' not in data:
            return jsonify({'error': 'Missing folder_path'}), 400
        
        folder_path = data['folder_path']
        if not os.path.exists(folder_path):
            return jsonify({'error': 'Folder does not exist'}), 400
        
        logging.info("Using optimized video scanning (default)")
        videos = video_processor.scan_folder_optimized(folder_path)
        
        return jsonify({'videos': videos})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/scan-folder-optimized', methods=['POST'])
def scan_folder_optimized():
    """Dedicated endpoint for optimized video scanning"""
    try:
        data = request.get_json()
        if not data or 'folder_path' not in data:
            return jsonify({'error': 'Missing folder_path'}), 400
        
        folder_path = data['folder_path']
        if not os.path.exists(folder_path):
            return jsonify({'error': 'Folder does not exist'}), 400
        
        logging.info("Using optimized video scanning via dedicated endpoint")
        videos = video_processor.scan_folder_optimized(folder_path)
        
        return jsonify({'videos': videos})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/scan-audio-folder', methods=['POST'])
def scan_audio_folder():
    try:
        data = request.get_json()
        if not data or 'folder_path' not in data:
            return jsonify({'error': 'Missing folder_path'}), 400
        
        folder_path = data['folder_path']
        if not os.path.exists(folder_path):
            return jsonify({'error': 'Folder does not exist'}), 400
        
        audios = video_processor.scan_audio_folder(folder_path)
        return jsonify({'audios': audios})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/process-batch', methods=['POST'])
def process_batch():
    try:
        data = request.get_json()
        if not data or ('folder_path' not in data and 'input_folder_path' not in data):
            return jsonify({'error': 'Missing required parameters'}), 400
        
        folder_path = data.get('folder_path', data.get('input_folder_path'))
        output_folder_path = data.get('output_folder_path', OUTPUT_FOLDER)
        
        # Validate output folder path
        if not os.path.exists(output_folder_path):
            os.makedirs(output_folder_path, exist_ok=True)
        
        # Validate numeric parameters
        video_count = data.get('video_count')
        if video_count is None:
            video_count = DEFAULT_VIDEO_COUNT
        else:
            video_count = int(video_count)
            
        video_duration = data.get('video_duration')
        if video_duration is None:
            video_duration = DEFAULT_VIDEO_DURATION
        else:
            video_duration = float(video_duration)
            
        # Add video_trim_mode parameter with default value 'fixed'
        video_trim_mode = data.get('video_trim_mode', 'fixed')
        
        # Validate video_trim_mode value
        if video_trim_mode not in ['fixed', 'random']:
            return jsonify({'error': 'video_trim_mode must be either "fixed" or "random"'}), 400
            
        output_count = data.get('output_count')
        if output_count is None:
            output_count = DEFAULT_OUTPUT_COUNT
        else:
            output_count = int(output_count)
        
        # Get pre-scanned videos if provided
        pre_scanned_videos = data.get('pre_scanned_videos')
        
        # Validate parameters
        if video_count < 1 or video_count > MAX_VIDEO_COUNT:
            return jsonify({'error': f'video_count must be between 1 and {MAX_VIDEO_COUNT}'}), 400
        
        if video_duration <= 0:
            return jsonify({'error': 'video_duration must be positive'}), 400
        
        if output_count < 1 or output_count > MAX_OUTPUT_COUNT:
            return jsonify({'error': f'output_count must be between 1 and {MAX_OUTPUT_COUNT}'}), 400
        
        # Create batch ID
        batch_id = str(uuid.uuid4())
        
        # Initialize batch status
        batch_status[batch_id] = {
            'status': 'processing',
            'progress': 0,
            'outputs': [],
            'error': None,
            'output_folder_path': output_folder_path
        }
        
        # Start processing in background
        def process():
            try:
                # Create a callback function to update progress
                def progress_callback(progress, message=None):
                    batch_status[batch_id]['progress'] = progress
                    if message:
                        batch_status[batch_id]['message'] = message
                
                outputs = video_processor.process_batch(
                    folder_path, video_count, video_duration, output_count, progress_callback, output_folder_path, video_trim_mode, pre_scanned_videos
                )
                
                batch_status[batch_id].update({
                    'status': 'completed',
                    'progress': 100,
                    'message': 'Processing completed',
                    'outputs': outputs
                })
            except Exception as e:
                batch_status[batch_id].update({
                    'status': 'error',
                    'progress': 0,
                    'error': str(e),
                    'message': f'Error: {str(e)}'
                })
        
        thread = threading.Thread(target=process)
        thread.daemon = True
        thread.start()
        
        return jsonify({'batch_id': batch_id, 'message': 'Processing started'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/process-video-audio-batch', methods=['POST'])
def process_video_audio_batch():
    try:
        data = request.get_json()
        if not data or 'video_folder_path' not in data or 'audio_folder_path' not in data:
            return jsonify({'error': 'Missing required parameters'}), 400
        
        video_folder_path = data['video_folder_path']
        audio_folder_path = data['audio_folder_path']
        output_folder_path = data.get('output_folder_path', OUTPUT_FOLDER)
        
        # Add audio_trim_mode parameter with default value 'fixed'
        audio_trim_mode = data.get('audio_trim_mode', 'fixed')
        
        # Validate audio_trim_mode value
        if audio_trim_mode not in ['fixed', 'random']:
            return jsonify({'error': 'audio_trim_mode must be either "fixed" or "random"'}), 400
        
        # Add audio_selection_mode parameter with default value 'unique'
        audio_selection_mode = data.get('audio_selection_mode', 'unique')
        
        # Validate audio_selection_mode value
        if audio_selection_mode not in ['unique', 'random']:
            return jsonify({'error': 'audio_selection_mode must be either "unique" or "random"'}), 400
        
        # Validate output folder path
        if not os.path.exists(output_folder_path):
            os.makedirs(output_folder_path, exist_ok=True)
        
        # Create batch ID
        batch_id = str(uuid.uuid4())
        
        # Initialize batch status
        batch_status[batch_id] = {
            'status': 'processing',
            'progress': 0,
            'outputs': [],
            'error': None,
            'output_folder_path': output_folder_path
        }
        
        # Start processing in background
        def process():
            try:
                # Create a callback function to update progress
                def progress_callback(progress, message=None):
                    batch_status[batch_id]['progress'] = progress
                    if message:
                        batch_status[batch_id]['message'] = message
                
                outputs = video_processor.process_video_audio_batch(
                    video_folder_path, audio_folder_path, output_folder_path, progress_callback, audio_trim_mode, audio_selection_mode
                )
                
                batch_status[batch_id].update({
                    'status': 'completed',
                    'progress': 100,
                    'message': 'Processing completed',
                    'outputs': outputs
                })
            except Exception as e:
                batch_status[batch_id].update({
                    'status': 'error',
                    'progress': 0,
                    'error': str(e),
                    'message': f'Error: {str(e)}'
                })
        
        thread = threading.Thread(target=process)
        thread.daemon = True
        thread.start()
        
        return jsonify({'batch_id': batch_id, 'message': 'Processing started'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/process-voice-adder', methods=['POST'])
def process_voice_adder():
    try:
        # Check if files are present
        if 'video_file' not in request.files or 'audio_file' not in request.files:
            return jsonify({'error': 'Missing video or audio file'}), 400
        
        video_file = request.files['video_file']
        audio_file = request.files['audio_file']
        
        # Check if files are selected
        if video_file.filename == '' or audio_file.filename == '':
            return jsonify({'error': 'No files selected'}), 400
        
        # Validate file types
        if not (video_file.filename.lower().endswith('.mp4')):
            return jsonify({'error': 'Invalid video file format. Only MP4 is supported.'}), 400
        
        if not (audio_file.filename.lower().endswith(('.mp3', '.ogg', '.wav'))):
            return jsonify({'error': 'Invalid audio file format. Only MP3, OGG, and WAV are supported.'}), 400
        
        # Get other parameters
        output_folder_path = request.form.get('output_folder_path', OUTPUT_FOLDER)
        original_audio_volume = request.form.get('original_audio_volume', '30')
        
        # Validate output folder path
        if not os.path.exists(output_folder_path):
            os.makedirs(output_folder_path, exist_ok=True)
        
        # Validate volume parameter
        try:
            original_audio_volume = int(original_audio_volume)
            if original_audio_volume < 0 or original_audio_volume > 100:
                return jsonify({'error': 'Original audio volume must be between 0 and 100'}), 400
        except ValueError:
            return jsonify({'error': 'Invalid original audio volume value'}), 400
        
        # Create batch ID
        batch_id = str(uuid.uuid4())
        
        # Initialize batch status
        batch_status[batch_id] = {
            'status': 'processing',
            'progress': 0,
            'outputs': [],
            'error': None,
            'output_folder_path': output_folder_path
        }
        
        # Save uploaded files
        video_filename = secure_filename(f"{batch_id}_video_{video_file.filename}")
        audio_filename = secure_filename(f"{batch_id}_audio_{audio_file.filename}")
        
        video_path = os.path.join(TEMP_FOLDER, video_filename)
        audio_path = os.path.join(TEMP_FOLDER, audio_filename)
        
        # Ensure temp folder exists
        os.makedirs(TEMP_FOLDER, exist_ok=True)
        
        video_file.save(video_path)
        audio_file.save(audio_path)
        
        # Start processing in background
        def process():
            try:
                # Create a callback function to update progress
                def progress_callback(progress, message=None):
                    batch_status[batch_id]['progress'] = progress
                    if message:
                        batch_status[batch_id]['message'] = message
                
                output_path = video_processor.process_voice_adder(
                    video_path, audio_path, output_folder_path, progress_callback, original_audio_volume
                )
                
                batch_status[batch_id].update({
                    'status': 'completed',
                    'progress': 100,
                    'message': 'Processing completed',
                    'outputs': [os.path.basename(output_path)]
                })
                
                # Clean up temp files
                try:
                    os.remove(video_path)
                    os.remove(audio_path)
                except Exception as e:
                    logging.warning(f"Error cleaning up temp files: {e}")
                    
            except Exception as e:
                batch_status[batch_id].update({
                    'status': 'error',
                    'progress': 0,
                    'error': str(e),
                    'message': f'Error: {str(e)}'
                })
                
                # Clean up temp files even on error
                try:
                    if os.path.exists(video_path):
                        os.remove(video_path)
                    if os.path.exists(audio_path):
                        os.remove(audio_path)
                except Exception as cleanup_error:
                    logging.warning(f"Error cleaning up temp files after error: {cleanup_error}")
        
        thread = threading.Thread(target=process)
        thread.daemon = True
        thread.start()
        
        return jsonify({'batch_id': batch_id, 'message': 'Processing started'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/process-voice-batch', methods=['POST'])
def process_voice_batch():
    try:
        data = request.get_json()
        if not data or 'video_folder_path' not in data or 'audio_folder_path' not in data:
            return jsonify({'error': 'Missing required parameters'}), 400
        
        video_folder_path = data['video_folder_path']
        audio_folder_path = data['audio_folder_path']
        output_folder_path = data.get('output_folder_path', OUTPUT_FOLDER)
        original_audio_volume = data.get('original_audio_volume', 30)
        
        # Validate folder paths
        if not os.path.exists(video_folder_path):
            return jsonify({'error': 'Video folder does not exist'}), 400
        
        if not os.path.exists(audio_folder_path):
            return jsonify({'error': 'Audio folder does not exist'}), 400
        
        # Validate output folder path
        if not os.path.exists(output_folder_path):
            os.makedirs(output_folder_path, exist_ok=True)
        
        # Validate volume parameter
        try:
            original_audio_volume = int(original_audio_volume)
            if original_audio_volume < 0 or original_audio_volume > 100:
                return jsonify({'error': 'Original audio volume must be between 0 and 100'}), 400
        except ValueError:
            return jsonify({'error': 'Invalid original audio volume value'}), 400
        
        # Create batch ID
        batch_id = str(uuid.uuid4())
        
        # Initialize batch status
        batch_status[batch_id] = {
            'status': 'processing',
            'progress': 0,
            'outputs': [],
            'error': None,
            'output_folder_path': output_folder_path
        }
        
        # Start processing in background
        def process():
            try:
                # Create a callback function to update progress
                def progress_callback(progress, message=None):
                    batch_status[batch_id]['progress'] = progress
                    if message:
                        batch_status[batch_id]['message'] = message
                
                outputs = video_processor.process_voice_batch(
                    video_folder_path, audio_folder_path, output_folder_path,
                    progress_callback, original_audio_volume
                )
                
                batch_status[batch_id].update({
                    'status': 'completed',
                    'progress': 100,
                    'message': 'Processing completed',
                    'outputs': outputs
                })
            except Exception as e:
                batch_status[batch_id].update({
                    'status': 'error',
                    'progress': 0,
                    'error': str(e),
                    'message': f'Error: {str(e)}'
                })
        
        thread = threading.Thread(target=process)
        thread.daemon = True
        thread.start()
        
        return jsonify({'batch_id': batch_id, 'message': 'Batch processing started'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/status/<batch_id>')
def get_status(batch_id):
    if batch_id not in batch_status:
        return jsonify({'error': 'Batch not found'}), 404
    
    return jsonify(batch_status[batch_id])

@app.route('/api/download/<batch_id>/<filename>')
def download_file(batch_id, filename):
    if batch_id not in batch_status:
        return jsonify({'error': 'Batch not found'}), 404
    
    if batch_status[batch_id]['status'] != 'completed':
        return jsonify({'error': 'Batch not completed'}), 400
    
    # Get the output folder path from batch status if available, otherwise use default
    if 'output_folder_path' in batch_status[batch_id]:
        output_folder = batch_status[batch_id]['output_folder_path']
    else:
        output_folder = OUTPUT_FOLDER
    
    file_path = os.path.join(output_folder, filename)
    if not os.path.exists(file_path):
        return jsonify({'error': 'File not found'}), 404
    
    return send_file(file_path, as_attachment=True, download_name=filename)

@app.route('/api/clear-cache', methods=['POST'])
def clear_cache():
    """Clear video cache to free up disk space."""
    try:
        from merge_videos import cleanup_old_cache_files
        import shutil
        
        # Force clean all cache files
        cache_folder = VIDEO_CACHE_FOLDER
        if os.path.exists(cache_folder):
            shutil.rmtree(cache_folder)
            os.makedirs(cache_folder, exist_ok=True)
            
        return jsonify({'success': True, 'message': 'Cache cleared successfully'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/system-info', methods=['GET'])
def get_system_info():
    """Get enhanced system information for performance monitoring."""
    try:
        import psutil
        import time
        from merge_videos import is_gpu_acceleration_available, get_cache_size
        
        # Get CPU and memory usage with enhanced metrics
        cpu_percent = psutil.cpu_percent(interval=1)
        cpu_count = psutil.cpu_count()
        cpu_freq = psutil.cpu_freq()
        
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        
        # Get enhanced cache information
        cache_size = get_cache_size()
        cache_folder = VIDEO_CACHE_FOLDER
        cache_file_count = 0
        if os.path.exists(cache_folder):
            cache_file_count = len([f for f in os.listdir(cache_folder) if os.path.isfile(os.path.join(cache_folder, f))])
        
        # Get GPU information
        gpu_available = is_gpu_acceleration_available()
        
        # Get performance metrics
        performance_metrics = {
            'fast_encoding_mode': FAST_ENCODING_MODE,
            'memory_efficient_mode': MEMORY_EFFICIENT_MODE,
            'smart_gpu_detection': SMART_GPU_DETECTION,
            'optimized_threading': OPTIMIZED_THREADING,
            'max_concurrent_tasks': PERFORMANCE_SETTINGS.get('max_concurrent_tasks', 8),
            'memory_limit_mb': PERFORMANCE_SETTINGS.get('memory_limit_mb', 4096)
        }
        
        # Get active processing information
        active_batches = len([batch_id for batch_id, status in batch_status.items() if status['status'] == 'processing'])
        
        return jsonify({
            'cpu_percent': cpu_percent,
            'cpu_count': cpu_count,
            'cpu_freq_current': cpu_freq.current if cpu_freq else None,
            'cpu_freq_max': cpu_freq.max if cpu_freq else None,
            'memory_percent': memory.percent,
            'memory_total': memory.total,
            'memory_available': memory.available,
            'memory_used': memory.used,
            'disk_percent': disk.percent,
            'disk_total': disk.total,
            'disk_free': disk.free,
            'disk_used': disk.used,
            'cache_size': cache_size,
            'cache_file_count': cache_file_count,
            'cache_enabled': ENABLE_CACHING,
            'max_workers': MAX_WORKERS,
            'video_quality': VIDEO_QUALITY,
            'video_preset': VIDEO_PRESET,
            'crf_value': CRF_VALUE,
            'gpu_acceleration_available': gpu_available,
            'gpu_acceleration_enabled': ENABLE_GPU_ACCELERATION,
            'gpu_codec': GPU_CODEC,
            'cpu_codec': FALLBACK_CPU_CODEC,
            'video_resize_mode': VIDEO_RESIZE_MODE,
            'performance_metrics': performance_metrics,
            'active_batches': active_batches,
            'total_batches': len(batch_status),
            'timestamp': time.time()
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/performance-stats', methods=['GET'])
def get_performance_stats():
    """Get detailed performance statistics for monitoring and optimization."""
    try:
        import psutil
        import time
        from merge_videos import get_cache_size
        
        # Get process information
        process = psutil.Process()
        process_cpu = process.cpu_percent()
        process_memory = process.memory_info()
        process_threads = process.num_threads()
        
        # Get system load averages
        load_avg = os.getloadavg() if hasattr(os, 'getloadavg') else [0, 0, 0]
        
        # Get cache efficiency metrics
        cache_size = get_cache_size()
        cache_folder = VIDEO_CACHE_FOLDER
        cache_stats = {
            'size_bytes': cache_size,
            'size_mb': cache_size / (1024 * 1024),
            'file_count': 0,
            'oldest_file': None,
            'newest_file': None
        }
        
        if os.path.exists(cache_folder):
            cache_files = []
            for filename in os.listdir(cache_folder):
                file_path = os.path.join(cache_folder, filename)
                if os.path.isfile(file_path):
                    file_stat = os.stat(file_path)
                    cache_files.append((file_path, filename, file_stat.st_mtime))
            
            cache_stats['file_count'] = len(cache_files)
            if cache_files:
                cache_files.sort(key=lambda x: x[2])
                cache_stats['oldest_file'] = cache_files[0][1]
                cache_stats['newest_file'] = cache_files[-1][1]
        
        # Get batch processing statistics
        batch_stats = {
            'total': len(batch_status),
            'processing': len([s for s in batch_status.values() if s['status'] == 'processing']),
            'completed': len([s for s in batch_status.values() if s['status'] == 'completed']),
            'error': len([s for s in batch_status.values() if s['status'] == 'error'])
        }
        
        return jsonify({
            'process': {
                'cpu_percent': process_cpu,
                'memory_rss': process_memory.rss,
                'memory_vms': process_memory.vms,
                'memory_percent': process.memory_percent(),
                'threads': process_threads,
                'create_time': process.create_time()
            },
            'system': {
                'load_avg_1min': load_avg[0],
                'load_avg_5min': load_avg[1],
                'load_avg_15min': load_avg[2],
                'cpu_count': psutil.cpu_count(),
                'memory_total': psutil.virtual_memory().total,
                'memory_available': psutil.virtual_memory().available
            },
            'cache': cache_stats,
            'batches': batch_stats,
            'settings': {
                'fast_encoding_mode': FAST_ENCODING_MODE,
                'memory_efficient_mode': MEMORY_EFFICIENT_MODE,
                'max_workers': MAX_WORKERS,
                'video_quality': VIDEO_QUALITY,
                'gpu_enabled': ENABLE_GPU_ACCELERATION
            },
            'timestamp': time.time()
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/update-settings', methods=['POST'])
def update_settings():
    """Update video processing settings."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'No data provided'}), 400
        
        # Update settings
        global VIDEO_QUALITY, ENABLE_CACHING, MAX_WORKERS, ENABLE_GPU_ACCELERATION, VIDEO_RESIZE_MODE
        
        if 'video_quality' in data and data['video_quality'] in ['low', 'medium', 'high']:
            VIDEO_QUALITY = data['video_quality']
            
        if 'enable_caching' in data and isinstance(data['enable_caching'], bool):
            ENABLE_CACHING = data['enable_caching']
            
        if 'max_workers' in data and isinstance(data['max_workers'], int):
            MAX_WORKERS = max(1, min(16, data['max_workers']))
            
        if 'enable_gpu_acceleration' in data and isinstance(data['enable_gpu_acceleration'], bool):
            ENABLE_GPU_ACCELERATION = data['enable_gpu_acceleration']
        
        if 'video_resize_mode' in data and data['video_resize_mode'] in ['fit', 'stretch', 'crop']:
            VIDEO_RESIZE_MODE = data['video_resize_mode']
        
        return jsonify({
            'success': True,
            'message': 'Settings updated successfully',
            'settings': {
                'video_quality': VIDEO_QUALITY,
                'enable_caching': ENABLE_CACHING,
                'max_workers': MAX_WORKERS,
                'enable_gpu_acceleration': ENABLE_GPU_ACCELERATION,
                'video_resize_mode': VIDEO_RESIZE_MODE
            }
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/gpu-info', methods=['GET'])
def get_gpu_info():
    """Get GPU information for monitoring."""
    try:
        from merge_videos import is_gpu_acceleration_available
        import subprocess
        import shutil
        
        # Check if ffmpeg is available
        ffmpeg_path = shutil.which('ffmpeg')
        ffmpeg_info = {
            'available': ffmpeg_path is not None,
            'path': ffmpeg_path if ffmpeg_path else 'Not found'
        }
        
        # Get FFmpeg version if available
        if ffmpeg_path:
            try:
                result = subprocess.run([ffmpeg_path, '-version'], capture_output=True, text=True)
                version_line = result.stdout.split('\n')[0] if result.stdout else 'Unknown'
                ffmpeg_info['version'] = version_line
            except Exception as e:
                ffmpeg_info['version'] = f'Error getting version: {str(e)}'
        
        # Check GPU acceleration
        gpu_available = is_gpu_acceleration_available()
        
        return jsonify({
            'gpu_acceleration_available': gpu_available,
            'gpu_acceleration_enabled': ENABLE_GPU_ACCELERATION,
            'gpu_codec': GPU_CODEC,
            'cpu_codec': FALLBACK_CPU_CODEC,
            'ffmpeg_info': ffmpeg_info,
            'max_workers': MAX_WORKERS
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/toggle-gpu', methods=['POST'])
def toggle_gpu():
    """Toggle GPU acceleration on/off."""
    try:
        global ENABLE_GPU_ACCELERATION
        
        data = request.get_json()
        if data and 'enable_gpu' in data:
            ENABLE_GPU_ACCELERATION = bool(data['enable_gpu'])
            
        return jsonify({
            'success': True,
            'message': f'GPU acceleration {"enabled" if ENABLE_GPU_ACCELERATION else "disabled"}',
            'gpu_acceleration_enabled': ENABLE_GPU_ACCELERATION
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/set-quality-profile', methods=['POST'])
def set_quality_profile():
    """Set quality profile for balancing performance and quality."""
    try:
        global VIDEO_PRESET, CRF_VALUE, TARGET_HEIGHT, TARGET_FPS
        
        data = request.get_json()
        if data and 'profile' in data and data['profile'] in QUALITY_PROFILES:
            profile = QUALITY_PROFILES[data['profile']]
            VIDEO_PRESET = profile['preset']
            CRF_VALUE = profile['crf']
            TARGET_HEIGHT = profile['height']
            TARGET_FPS = profile['fps']
            
            return jsonify({
                'success': True,
                'message': f'Quality profile set to {data["profile"]}',
                'profile': data['profile'],
                'settings': {
                    'preset': VIDEO_PRESET,
                    'crf': CRF_VALUE,
                    'height': TARGET_HEIGHT,
                    'fps': TARGET_FPS
                }
            })
        else:
            return jsonify({'error': 'Invalid profile'}), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/set-resize-mode', methods=['POST'])
def set_resize_mode():
    """Set video resize mode for handling different aspect ratios."""
    try:
        from config import VIDEO_RESIZE_MODE as CONFIG_VIDEO_RESIZE_MODE
        
        data = request.get_json()
        if data and 'resize_mode' in data and data['resize_mode'] in ['fit', 'stretch', 'crop']:
            # Update the global variable
            global VIDEO_RESIZE_MODE
            VIDEO_RESIZE_MODE = data['resize_mode']
            
            return jsonify({
                'success': True,
                'message': f'Video resize mode set to {data["resize_mode"]}',
                'resize_mode': VIDEO_RESIZE_MODE,
                'description': {
                    'fit': 'Fit within target dimensions while maintaining aspect ratio (may have different sizes)',
                    'stretch': 'Force exact dimensions (may distort aspect ratio)',
                    'crop': 'Crop to fit within target dimensions while maintaining aspect ratio'
                }.get(VIDEO_RESIZE_MODE, '')
            })
        else:
            return jsonify({'error': 'Invalid resize_mode. Must be one of: fit, stretch, crop'}), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/logs', methods=['GET'])
def get_logs():
    """Get application logs for debugging."""
    try:
        import tempfile
        import os
        
        # Create a temporary file to store logs
        with tempfile.NamedTemporaryFile(delete=False, suffix='.log') as temp_file:
            temp_path = temp_file.name
        
        # Redirect logs to the temporary file
        import logging
        
        # Create a new logger for this request
        logger = logging.getLogger('debug_logger')
        logger.setLevel(logging.INFO)
        
        # Create a file handler
        file_handler = logging.FileHandler(temp_path)
        file_handler.setLevel(logging.INFO)
        
        # Create a formatter and set it for the handler
        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        file_handler.setFormatter(formatter)
        
        # Add the handler to the logger
        logger.addHandler(file_handler)
        
        # Log some debug information
        logger.info(f"Video Quality: {VIDEO_QUALITY}")
        logger.info(f"Cache Enabled: {ENABLE_CACHING}")
        logger.info(f"Max Workers: {MAX_WORKERS}")
        logger.info(f"Video Codec: {VIDEO_CODEC}")
        logger.info(f"Video Preset: {VIDEO_PRESET}")
        logger.info(f"Target FPS: {TARGET_FPS}")
        logger.info(f"Target Height: {TARGET_HEIGHT}")
        logger.info(f"Video Bitrate: {VIDEO_BITRATE}")
        logger.info(f"CRF Value: {CRF_VALUE}")
        logger.info(f"GPU Acceleration Enabled: {ENABLE_GPU_ACCELERATION}")
        logger.info(f"GPU Codec: {GPU_CODEC}")
        logger.info(f"CPU Codec: {FALLBACK_CPU_CODEC}")
        
        # Check GPU availability
        from merge_videos import is_gpu_acceleration_available
        gpu_available = is_gpu_acceleration_available()
        logger.info(f"GPU Acceleration Available: {gpu_available}")
        if gpu_available:
            logger.info("GPU acceleration is available and will be used if enabled")
        else:
            logger.info("GPU acceleration is not available, will use CPU-based encoding")
        
        # Remove the handler to prevent duplicate logs in future requests
        logger.removeHandler(file_handler)
        file_handler.close()
        
        # Read the logs from the temporary file
        with open(temp_path, 'r') as log_file:
            logs = log_file.read()
        
        # Clean up the temporary file
        os.unlink(temp_path)
        
        return jsonify({'logs': logs})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def logo():
    if os_name == "Linux" or os_name == "Darwin":
        os.system('clear')
    elif os_name == "Windows":
        os.system('cls')
    
    logo = """
█▀▄▀█ █▀▀█ █░░█ ░░░ █▀▀▄   ▀█▀ █▀▀ █▀▀ █░░█
█░▀░█ █▄▄█ ▄▀▀▄ ▀▀▀ █░░█   ░█░ █▀▀ █░░ █▀▀█
▀░░░▀ ▀░░▀ ▀░░▀ ░░░ ▀▀▀    ░▀░ ▀▀▀ ▀▀▀ ▀░░▀
        
            Copyright By : Adam Baylin
    """
    print (Fore.GREEN + Style.BRIGHT + logo)

def open_browser():
    """Open browser after a short delay"""
    # Check if we're in the main process (not the reloader subprocess)
    # Flask reloader sets the 'WERKZEUG_RUN_MAIN' environment variable in the subprocess
    is_main_process = os.environ.get('WERKZEUG_RUN_MAIN') is None
    
    if is_main_process:
        time.sleep(2)
        webbrowser.open('http://127.0.0.1:5001')
        
    else: pass

if __name__ == '__main__':
    logo()
    # Start browser in a separate thread
    browser_thread = threading.Thread(target=open_browser, daemon=True, name="BrowserOpener")
    browser_thread.start()
    app.run(debug=DEBUG, host='0.0.0.0', port=5001)