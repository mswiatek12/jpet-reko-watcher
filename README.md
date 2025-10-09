# JPet Reko Watcher

A file watcher for JPet reconstruction processing that automatically processes HLD files with range 0-1000.

## Features

- **Environment-based configuration**: All settings are configurable via `.env` file
- **Comprehensive logging**: Both file and console logging with detailed information
- **File detection logging**: Logs when files are detected and processing starts
- **Output directory management**: Analyzed files are automatically saved to configured output directory
- **Better error handling**: Robust error handling with timeouts and retry logic
- **Statistics tracking**: Monitor processing progress and performance
- **Thread-safe operations**: Proper synchronization for concurrent file processing
- **Graceful shutdown**: Clean shutdown on interrupt signals
- **Single range processing**: Processes each HLD file with range 0-1000 only

## Installation

1. Install Python dependencies:
```bash
pip install -r requirements.txt
```

2. Create a `.env` file with your configuration (see Configuration section below)

## Configuration

Create a `.env` file in the same directory as the script with the following settings:

```env
# JPet Reko Watcher Configuration
WATCH_DIR=~/j-pet-files                    # Directory to watch for .hld files
OUTPUT_DIR=~/j-pet-files/output            # Directory for output files
MAX_CONCURRENT_JOBS=4                      # Maximum concurrent processing jobs
STABILITY_CHECK_INTERVAL=5                 # Seconds to wait when checking file stability
WATCH_INTERVAL=10                          # Seconds between directory scans
MIN_OUTPUT_SIZE=5000                       # Minimum output file size in bytes
```

## Processing Details

The application processes each HLD file using the following command:
```bash
./ModularDetectorAnalysis.x -t hld -k mod -f <hld_file> -i 38 -l modular_setup_clinical_fixed_ds.json -u userParams.json -r 0 1000
```

**Required files in WATCH_DIR:**
- `ModularDetectorAnalysis.x` - The reconstruction executable
- `modular_setup_clinical_fixed_ds.json` - Setup configuration file
- `userParams.json` - User parameters file

**Output:**
- Each processed file creates: `<filename>_0_1000.root` in the output directory
- Log files: `<filename>_0_1000.log` in the output directory
- All analyzed files will "pop out" in the configured OUTPUT_DIR directory

## Usage

Run the watcher:
```bash
python jpet_reko_watcher.py
```

The application will:
1. Load configuration from `.env`
2. Create necessary directories if they don't exist
3. Start watching the configured directory for `.hld` files
4. Log when files are detected and processing starts
5. Process stable files with range 0-1000 using the JPet reconstruction tool
6. Save analyzed files to the output directory
7. Log all activities to both console and `logs/jpet_watcher.log`

## Logging

Logs are stored in the `logs/` directory with the following features:
- **File logging**: All logs are saved to `logs/jpet_watcher.log`
- **Console output**: Real-time logging to console
- **Structured format**: Timestamp, logger name, level, and message
- **Statistics**: Periodic reporting of processing statistics

## Architecture

The application is organized into three main classes:

- **Config**: Manages all configuration settings from environment variables
- **FileProcessor**: Handles file processing and reconstruction tasks
- **FileWatcher**: Main watcher loop that monitors directories and coordinates processing

## Error Handling

The application includes comprehensive error handling:
- **File stability checks**: Ensures files are complete before processing
- **Process timeouts**: 1-hour timeout for reconstruction processes
- **Directory validation**: Automatic creation of missing directories
- **Graceful degradation**: Continues operation even if individual files fail

## Statistics

The application tracks:
- Number of files processed
- Number of files successfully processed
- Number of errors encountered
- Currently processing files

Statistics are logged periodically and can be used for monitoring and debugging.

## Stopping the Application

Use `Ctrl+C` to gracefully stop the application. The watcher will:
1. Stop accepting new files for processing
2. Allow currently processing files to complete
3. Log shutdown information
4. Exit cleanly 