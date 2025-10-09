import os
import time
import subprocess
import threading
import logging
from pathlib import Path
from collections import defaultdict
from dotenv import load_dotenv
from typing import Optional

# load environment variables
load_dotenv()

# configure logging
def setup_logging():
    """Setup logging configuration with both file and console handlers."""
    log_format = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    
    # create logs directory if it doesn't exist
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)
    
    # configure logging
    logging.basicConfig(
        level=logging.INFO,
        format=log_format,
        handlers=[
            logging.FileHandler(log_dir / "jpet_watcher.log"),
            logging.StreamHandler()
        ]
    )
    
    return logging.getLogger(__name__)

logger = setup_logging()

class Config:
    """Configuration class to manage all settings from environment variables."""

    def __init__(self):
        self.watch_dir = Path(os.getenv('RAW_DATA_DIR', '/opt/j-pet-files/data')).expanduser()
        self.config_dir = Path(os.getenv('SETUP_DIR', '/opt/j-pet-files/config')).expanduser()
        self.output_dir = Path(os.getenv('OUTPUT_DIR', '/opt/j-pet-files/output')).expanduser()

        self.max_concurrent_jobs = int(os.getenv('MAX_CONCURRENT_JOBS', '4'))
        self.stability_check_interval = int(os.getenv('STABILITY_CHECK_INTERVAL', '5'))
        self.watch_interval = int(os.getenv('WATCH_INTERVAL', '10'))
        self.min_output_size = int(os.getenv('MIN_OUTPUT_SIZE', '1'))
        self.executable_path = os.getenv('MODULAR_DETECTOR_EXECUTABLE', './ModularDetectorAnalysis.x')

    def validate(self):
        """Validate configuration paths."""
        for path, desc in [(self.watch_dir, "Watch directory"),
                           (self.config_dir, "Config directory"),
                           (self.output_dir, "Output directory")]:
            if not path.exists():
                logger.info(f"{desc} {path} does not exist. Creating...")
                path.mkdir(parents=True, exist_ok=True)

        logger.info(f"Configuration loaded:\n"
                    f"  Watch dir = {self.watch_dir}\n"
                    f"  Config dir = {self.config_dir}\n"
                    f"  Output dir = {self.output_dir}\n"
                    f"Executable path = {self.executable_path}")


class FileProcessor:
    """Handles file processing and reconstruction tasks."""
    
    def __init__(self, config: Config):
        self.config = config
        self.processing_files = set()
        self.processed_files = set()  # track successfully processed files
        self.lock = threading.Lock()
        self.stats = {
            'files_processed': 0,
            'files_successful': 0,
            'errors': 0
        }
    
    def is_file_stable(self, filepath: Path) -> bool:
        """Check if a file has stopped growing (is stable)."""
        try:
            size1 = filepath.stat().st_size
            time.sleep(self.config.stability_check_interval)
            size2 = filepath.stat().st_size
            return size1 == size2
        except OSError as e:
            logger.error(f"Error checking file stability for {filepath}: {e}")
            return False
    
    def run_reconstruction(self, hld_path: Path, start_time: int, end_time: int, output_path: Path) -> bool:
        # check required files
        setup_file = self.config.config_dir / "modular_setup_clinical_fixed_ds.json"
        user_params_file = self.config.config_dir / "userParams.json"

        
        if not setup_file.exists():
            logger.error(f"Required setup file not found: {setup_file}")
            return False
        
        if not user_params_file.exists():
            logger.error(f"Required user params file not found: {user_params_file}")
            return False
        
        cmd = [
            self.config.executable_path,
            "-t", "hld",
            "-k", "mod",
            "-f", str(hld_path),
            "-i", "38",
            "-l", str(setup_file),
            "-u", str(user_params_file),
            "-r", "0", "200"
        ]
        
        # check if executable exists
        executable_path = Path(self.config.executable_path)
        if not executable_path.exists():
            logger.error(f"Executable not found: {executable_path}")
            logger.error("Please set the correct path in MODULAR_DETECTOR_EXECUTABLE environment variable")
            logger.error("Example: export MODULAR_DETECTOR_EXECUTABLE=/path/to/ModularDetectorAnalysis.x")
            return False
        
        try:
            logger.info(f"Running reconstruction: {hld_path.name} [0-1000]")
            logger.info(f"Command: {' '.join(cmd)}")
            logger.info(f"Working directory: {self.config.watch_dir}")
            result = subprocess.run(
                cmd, 
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=self.config.watch_dir,
                timeout=3600  # 1 hour timeout
            )
            
            if result.returncode == 0:
                logger.info(f"Reconstruction completed successfully: {output_path.name}")
                logger.info(f"Analyzed file created: {output_path}")
                return True
            else:
                logger.error(f"Reconstruction failed with return code {result.returncode}: {output_path.name}")
                if result.returncode == 127:
                    logger.error("Command not found. Please check the executable path.")
                return False
                
        except subprocess.TimeoutExpired:
            logger.error(f"Reconstruction timed out: {output_path.name}")
            return False
        except Exception as e:
            logger.error(f"Error during reconstruction: {e}")
            return False
    
    def process_file_once(self, hld_path: Path):
        """Process a single HLD file with range 0-1000 only."""
        base_name = hld_path.stem
        # create output subdirectory matching input's parent folder name
        relative_subdir = hld_path.parent.name
        output_subdir = self.config.output_dir / relative_subdir
        output_subdir.mkdir(parents=True, exist_ok=True)

        output_file = output_subdir / f"{base_name}_0_1000.root"

        
        # check if already processed
        if hld_path in self.processed_files:
            logger.info(f"File already processed: {hld_path.name}")
            return True
        
        # check if output already exists and is valid
        if output_file.exists() and output_file.stat().st_size >= self.config.min_output_size:
            logger.info(f"Output file already exists and is valid: {output_file.name}")
            self.processed_files.add(hld_path)
            return True
        
        logger.info(f"Processing file: {hld_path.name} with range 0-1000")
        logger.info(f"Output will be saved to: {output_file}")
        
        if self.run_reconstruction(hld_path, 0, 1000, output_file):
            # verify the output file was actually created and is valid
            if output_file.exists() and output_file.stat().st_size >= self.config.min_output_size:
                self.stats['files_successful'] += 1
                self.processed_files.add(hld_path)
                logger.info(f"Successfully processed {hld_path.name} -> {output_file.name}")
                return True
            else:
                logger.error(f"Reconstruction completed but output file is missing or too small: {output_file.name}")
                self.stats['errors'] += 1
                return False
        else:
            self.stats['errors'] += 1
            logger.error(f"Failed to process {hld_path.name}")
            return False
    
    def process_file(self, hld_path: Path):
        """Process a single HLD file."""
        with self.lock:
            self.processing_files.add(hld_path)
        
        try:
            logger.info(f"Starting processing of {hld_path.name}")
            success = self.process_file_once(hld_path)
            if success:
                self.stats['files_processed'] += 1
                logger.info(f"Successfully processed {hld_path.name}")
            else:
                logger.error(f"Failed to process {hld_path.name}")
        except Exception as e:
            self.stats['errors'] += 1
            logger.error(f"Error processing {hld_path.name}: {e}")
        finally:
            with self.lock:
                self.processing_files.remove(hld_path)
    
    def get_stats(self) -> dict:
        """Get current processing statistics."""
        with self.lock:
            return {
                'files_processed': self.stats['files_processed'],
                'files_successful': self.stats['files_successful'],
                'errors': self.stats['errors'],
                'currently_processing': len(self.processing_files)
            }

class FileWatcher:
    """Main file watcher class."""
    
    def __init__(self, config: Config):
        self.config = config
        self.processor = FileProcessor(config)
        self.running = False
    
    def watch_folder(self):
        """Main watching loop."""
        logger.info(f"Starting file watcher on {self.config.watch_dir}")
        self.running = True
        
        while self.running:
            try:
                # find all HLD files inside subdirectories starting with "DJ"
                hld_files = [f for f in self.config.watch_dir.rglob("*.hld") if "DJ_" in f.parent.name]
                for hld_file in hld_files:
                    if not self.running:
                        break
                    
                    # skip if already being processed
                    if hld_file in self.processor.processing_files:
                        continue
                    
                    # skip if already processed
                    if hld_file in self.processor.processed_files:
                        continue
                    
                    # check if file is stable
                    if self.processor.is_file_stable(hld_file):
                        with self.processor.lock:
                            if len(self.processor.processing_files) >= self.config.max_concurrent_jobs:
                                logger.debug("Maximum concurrent jobs reached, skipping...")
                                continue
                        
                        logger.info(f"Detected file: {hld_file.name}. Starting processing...")
                        threading.Thread(
                            target=self.processor.process_file, 
                            args=(hld_file,),
                            daemon=True
                        ).start()
                
                # log statistics periodically
                stats = self.processor.get_stats()
                logger.info(f"Stats: {stats}")
                
                time.sleep(self.config.watch_interval)
                
            except KeyboardInterrupt:
                logger.info("Received interrupt signal, shutting down...")
                self.running = False
                break
            except Exception as e:
                logger.error(f"Error in watch loop: {e}")
                time.sleep(self.config.watch_interval)
    
    def stop(self):
        """Stop the watcher."""
        self.running = False

def main():
    """Main entry point."""
    try:
        logger.info("Starting JPET Reko Watcher program...")
        
        # load and validate configuration
        config = Config()
        config.validate()
        
        logger.info(f"Program initialized successfully. Watching directory: {config.watch_dir}")
        logger.info(f"Analyzed files will be output to: {config.output_dir}")
        
        # create and start watcher
        watcher = FileWatcher(config)
        watcher.watch_folder()
        
    except KeyboardInterrupt:
        logger.info("Application interrupted by user")
    except Exception as e:
        logger.error(f"Application error: {e}")
        raise

if __name__ == "__main__":
    main()