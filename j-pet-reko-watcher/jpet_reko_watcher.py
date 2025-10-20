import os
import time
import subprocess
import threading
from pathlib import Path
from collections import defaultdict
from dotenv import load_dotenv
from loguru import logger

load_dotenv()

logger.remove()
logger.add(
    lambda msg: print(msg, end=""),
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
    level="INFO"
)

class Config:
    def __init__(self):
        self.watch_dir = Path(os.getenv('RAW_DATA_DIR', '/opt/j-pet-files/data')).expanduser()
        self.config_dir = Path(os.getenv('SETUP_DIR', '/opt/j-pet-files/config')).expanduser()
        self.output_dir = Path(os.getenv('OUTPUT_DIR', '/opt/j-pet-files/output')).expanduser()

        self.max_concurrent_jobs = int(os.getenv('MAX_CONCURRENT_JOBS', '4'))
        self.stability_check_interval = int(os.getenv('STABILITY_CHECK_INTERVAL', '5'))
        self.watch_interval = int(os.getenv('WATCH_INTERVAL', '10'))
        self.min_output_size = int(os.getenv('MIN_OUTPUT_SIZE', '1'))
        self.executable_path = os.getenv('MODULAR_DETECTOR_EXECUTABLE', './ModularDetectorAnalysis.x')
        self.timeslot = int(os.getenv('TIMESLOT', '1000'))

    def validate(self):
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
    def __init__(self, config: Config):
        self.config = config
        self.processing_files = set()
        self.processed_files = set()
        self.lock = threading.Lock()
        self.stats = {
            'files_processed': 0,
            'files_successful': 0,
            'errors': 0
        }
    
    def is_file_stable(self, filepath: Path) -> bool:
        try:
            size1 = filepath.stat().st_size
            time.sleep(self.config.stability_check_interval)
            size2 = filepath.stat().st_size
            return size1 == size2
        except OSError as e:
            logger.error(f"Error checking file stability for {filepath}: {e}")
            return False
    
    def is_ready(self) -> bool:
        setup_file = self.config.config_dir / "modular_setup_clinical_fixed_ds.json"
        user_params_file = self.config.config_dir / "userParams.json"
        executable_path = Path(self.config.executable_path)
        
        if not setup_file.exists():
            logger.error(f"Required setup file not found: {setup_file}")
            return False
        
        if not user_params_file.exists():
            logger.error(f"Required user params file not found: {user_params_file}")
            return False
        
        if not executable_path.exists():
            logger.error(f"Executable not found: {executable_path}")
            logger.error("Please set the correct path to the executable")
            logger.error("Example: export MODULAR_DETECTOR_EXECUTABLE=/path/to/ModularDetectorAnalysis.x")
            return False
        
        return True
    
    def run_reconstruction(self, hld_path: Path, output_path: Path) -> bool:
        if not self.is_ready():
            return False
        
        setup_file = self.config.config_dir / "modular_setup_clinical_fixed_ds.json"
        user_params_file = self.config.config_dir / "userParams.json"
        
        cmd = [
            self.config.executable_path,
            "-t", "hld",
            "-k", "mod",
            "-f", str(hld_path),
            "-i", "38",
            "-l", str(setup_file),
            "-u", str(user_params_file),
            "-r", "0", str(self.config.timeslot),
            "-d", str(output_path.parent)
        ]
        
        try:
            logger.info(f"Running reconstruction: {hld_path.name} [0-{self.config.timeslot}]")
            logger.info(f"Command: {' '.join(cmd)}")
            logger.info(f"Working directory: {self.config.watch_dir}")
            
            result = subprocess.run(
                cmd, 
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=self.config.watch_dir,
                timeout=3600
            )
            
            if result.returncode == 0:
                logger.info(f"Reconstruction completed successfully: {output_path.name}")
                logger.info(f"Output file created: {output_path}")
                if result.stdout.strip():
                    logger.debug(f"Process output: {result.stdout.strip()}")
                return True
            else:
                logger.error(f"Reconstruction failed with return code {result.returncode}: {output_path.name}")
                if result.stderr.strip():
                    logger.error(f"Process error output: {result.stderr.strip()}")
                if result.stdout.strip():
                    logger.error(f"Process output: {result.stdout.strip()}")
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
        output_file = self.get_expected_output_path(hld_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"Processing file: {hld_path.name} with range 0-{self.config.timeslot}")
        logger.info(f"Output will be saved to: {output_file}")
        
        if self.run_reconstruction(hld_path, self.config.timeslot, output_file):
            self.stats['files_successful'] += 1
            self.processed_files.add(hld_path)
            logger.info(f"Successfully processed {hld_path.name} -> {output_file.name}")
            return True
        else:
            self.stats['errors'] += 1
            logger.error(f"Failed to process {hld_path.name}")
            return False
    
    def process_file(self, hld_path: Path):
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
        with self.lock:
            return {
                'files_processed': self.stats['files_processed'],
                'files_successful': self.stats['files_successful'],
                'errors': self.stats['errors'],
                'currently_processing': len(self.processing_files)
            }

    def get_expected_output_path(self, hld_path: Path) -> Path:
        base_name = hld_path.stem
        relative_subdir = hld_path.parent.name
        output_subdir = self.config.output_dir / relative_subdir
        return output_subdir / f"{base_name}_0_{self.config.timeslot}.root"

    def has_reconstruction_output(self, hld_path: Path) -> bool:
        output_file = self.get_expected_output_path(hld_path)
        try:
            return output_file.exists() and output_file.stat().st_size >= self.config.min_output_size
        except OSError:
            return False

class FileWatcher:    
    def __init__(self, config: Config):
        self.config = config
        self.processor = FileProcessor(config)
        self.running = False
    
    def watch_folder(self):
        logger.info(f"Starting file watcher on {self.config.watch_dir}")
        self.running = True
        
        while self.running:
            try:
                hld_files = [f for f in self.config.watch_dir.rglob("*.hld") if "DJ_" in f.parent.name]
                for hld_file in hld_files:
                    if not self.running:
                        break
                    
                    if hld_file in self.processor.processing_files:
                        continue
                    
                    if hld_file in self.processor.processed_files:
                        continue

                    if self.processor.has_reconstruction_output(hld_file):
                        self.processor.processed_files.add(hld_file)
                        logger.info(f"Skipping {hld_file.name}: reconstruction output already exists")
                        continue
                    
                    if not self.processor.is_file_stable(hld_file):
                        continue
                    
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
        self.running = False

def main():
    try:
        logger.info("Starting JPET Reko Watcher program...")
        
        config = Config()
        config.validate()
        
        logger.info(f"Program initialized successfully. Watching directory: {config.watch_dir}")
        logger.info(f"Analyzed files will be output to: {config.output_dir}")
        
        watcher = FileWatcher(config)
        watcher.watch_folder()
        
    except KeyboardInterrupt:
        logger.info("Application interrupted by user")
    except Exception as e:
        logger.error(f"Application error: {e}")
        raise

if __name__ == "__main__":
    main()