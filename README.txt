nDisplay Render Manager | Windows x64 user guide

Getting started
1. Choose Image processing or Video processing. For video, select the source type before adding files. Each video source has its own input list.
2. Drag in files or folders. Expected VPs defaults to Auto for new queues. Select an exact count to catch a missing final viewport or use Watch folder. Saved counts are restored per source. Hover over a control or focus it and press F1 for help. Press Esc to dismiss a tip. More also offers Add subfolders and Paste paths. Press F5 to refresh a folder.
3. Select a job to see its thumbnails. Auto preview starts on. Only the selected job is decoded in the background. Uncheck Auto preview to disable automatic loading for both tabs. The app remembers your preference. Drag a thumbnail to change its position. Expand opens a full-size panorama on demand. Scroll to zoom, drag to pan and double-click to fit.
4. Select your output settings. Preflight checks the queue without exporting. View report lists warnings, estimated space, destinations and failures. Run queue starts the export.

Stitch order
Names are case-insensitive. A folder, shot, naming convention and frame define a set.
1. For multiple nodes, Node1VP_0, Node1VP_1, Node2VP_0 and Node2VP_1 form one set in that order. The same VP number can occur on different nodes. Stage.Node1VP_0.0042.exr includes a shot and frame. Count all views across all nodes for Expected VPs.
2. Use VP_0, VP_1 and so on. The last number in Shot.VP_0.0042.exr is the frame.
3. Use all three directions in Left, Center, Right order. Examples include Left.mov, Center.mov and Right.mov or Shot_Left.0042.exr, Shot_Center.0042.exr and Shot_Right.0042.exr. The direction can precede the shot name. Use dots, underscores, spaces or hyphens to separate words.
4. Otherwise, trailing numbers sort numerically. Wall_01, Wall_2 and Wall_10 stitch in that order. This also works with Wall1 or numbers alone. For frame sequences, use explicit viewport names or choose EXR sequence for already assembled frames.
Unknown names, duplicate positions and incomplete sets are reported and skipped. Use Auto for complete VP sets, three named directions, or at least two unique numerical suffixes.

Correct a stitch
Expand jobs or folders to see their files. Drag a file or job onto another job, or select files using Ctrl or Shift and click Join (Ctrl+G). Drop files from Explorer onto an existing job to add them directly. Drop them on empty space for automatic grouping. The target files come first.
Manual jobs keep their membership and order after refresh or restart. Drag files within a job or drag preview tiles to reorder them. Ctrl+Z undoes the latest grouping. More > Auto-group selected restores automatic detection. Files stay in place on disk.
Use these controls for image stitches, MOV viewports and EXR viewports. Each EXR movie frame needs its own set. Folder watch uses automatic naming.

Image processing
Choose EXR, JPEG, PNG, PNG 16-bit or TIFF 16-bit. The EXR + options also write the original precision panorama. OCIO applies to previews and converted outputs. EXR preserves the source channel types. PNG and TIFF can keep an available A channel when Remove alpha is cleared. JPEG has no alpha.
Review PDF accepts merged JPEG, PNG and TIFF images, optionally paired with _Top files or numbered HighresScreenshot images. End the filename template in _merged for PDF discovery.

Video processing
MOV viewports stitches synchronized ProRes or NotchLC clips. Single MOV converts one clip per job. MOV frame limits are zero-based, inclusive and use the original frame rate. Keep first clip audio copies the first audio stream as PCM when available.
EXR viewports assembles files like City.VP_0.0100.exr or City_Left.0100.exr into one MOV per shot. EXR sequence takes one complete frame per file, e.g. City.0100.exr or City.0100_merged.exr. Choose the playback frame rate. Missing or repeated frame numbers block that movie. Both EXR modes use the OCIO settings shared with Image processing.
ProRes supports 422 Proxy, LT, standard, HQ, 4444 and 4444 XQ. Use even dimensions and a 4444 profile for alpha.
NotchLC is an experimental CPU encoder bundled with the app. It uses 4x4 blocks and LZ4, with optional alpha. Width and height must both be multiples of four. The app checks each finished file with bundled FFmpeg before publishing. Check a short clip on your target media server before a production run. This writer has not been certified by Notch or tested on a hardware media server.

Queue and output
For EXR frame ranges enter inclusive frame numbers. Leave either limit blank for an open end. Source folder is the default. Select Custom folder to redirect outputs, or Ask for loose files to choose individual destinations. Existing files are skipped unless Replace existing outputs is checked. Watch never replaces files.
The default template is {name}_merged. Extensions are automatic. Tokens include {name} for the generated name, {shot} for the shot, {frame} for the frame, {folder} for the source directory name, {first} and {last} for a sequence, {format} for the extension without a dot, and {codec} for the codec. For example, {folder}_{shot}_{frame}_merged preserves each frame number. Choose a separate output directory for custom names that could look like source files.
Preflight decodes media to check corruption, validates viewport order, dimensions, frame continuity, channel compatibility, movie rate and duration, and checks output collisions and disk budget. Different viewport widths are allowed and reported. Run queue automatically does a faster check before exporting. Compressed size estimates are approximate.
Pause and Stop take effect at a file or frame boundary. Resume continues the current run. Retry failed rechecks just the failed jobs. After a restart, run the restored queue with replacement off to skip completed files. An interrupted movie restarts from the first selected frame. Notify on completion enables a brief desktop message and sound.
Watch folder is available for image stitches and MOV viewport sets. Select an exact count and keep the app open. Sets need 30 seconds of stable file sizes and modification times.
Settings, queue paths and ordering are saved in %APPDATA%\EXR Stitcher. Watch and replacement are off after restart. Queue files contain references to the source media. No personal settings or source media are included in the release.

Compatibility references for the experimental writer
https://github.com/FFmpeg/FFmpeg/blob/master/libavcodec/notchlc.c
https://fate-suite.ffmpeg.org/notchlc/
