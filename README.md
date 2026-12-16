# nDisplay Render Manager

Stitch Unreal Engine nDisplay viewports into a single wide image or movie on Windows. Drag in a render folder, check the viewport order on one frame, then export a shot or an entire queue.

The standalone Windows x64 build includes Python, FFmpeg, FFprobe, a built-in ACES configuration and an experimental CPU NotchLC encoder. You can process renders without installing Unreal Engine or a separate codec pack on the workstation.

## Choose a workflow

| What you have | Where to start | What you can export |
| --- | --- | --- |
| EXR tiles for a still or a series of frames | **Image processing** | Stitched EXR, JPEG, PNG, 16-bit PNG or 16-bit TIFF. Choose an EXR + option to save both versions. |
| EXR tiles for each frame of a shot | **Video processing → EXR viewports** | One stitched MOV per shot |
| A sequence of complete EXR frames | **Video processing → EXR sequence** | One MOV at the selected frame rate |
| Synchronized ProRes or NotchLC clips | **Video processing → MOV viewports** | One wide MOV with optional audio from the first clip |
| Individual MOV files | **Video processing → Single MOV** | A separate converted movie for each clip |

## Stitch a first frame

Suppose your render folder contains these three files.

```text
Stage_Left.0042.exr
Stage_Center.0042.exr
Stage_Right.0042.exr
```

1. Open **Image processing** and drop the folder onto the queue. Leave **Expected VPs** on **Auto**.
2. Select a job to preview it. **Auto preview** starts on and loads only the selected job in the background. Switch it off to skip automatic previews on both tabs. The app remembers this choice. Drag thumbnails to change the order for that shot. **Expand** opens a panorama you can zoom and pan, even with automatic previews off.
3. Choose **EXR + PNG**. Set **Filename** to `{shot}_{frame}_merged` to keep the original frame number.
4. Click **Preflight**, then read **View report** for missing inputs, incompatible media, output conflicts and estimated disk use.
5. Click **Run queue**. This example writes `Stage_0042_merged.exr` and `Stage_0042_merged.png`. Existing outputs are skipped by default.

To make a movie from the same shot, add the remaining frames in **Video processing → EXR viewports**, choose the frame rate and codec, then run the queue.

## How viewport order works

The app groups files by folder, shot, frame and naming convention. It checks names in the following order, ignoring case.

| Convention | Examples in stitch order | Rule |
| --- | --- | --- |
| Node and viewport | `Node1VP_0.exr`, `Node1VP_1.exr`, `Node2VP_0.exr`, `Node2VP_1.exr` | Sort by node number, then viewport number. A viewport ID can repeat on another node. |
| Explicit viewport | `Stage.VP_0.0042.exr`, `Stage.VP_1.0042.exr` | Viewports start at zero. The final number is the frame. |
| Direction | `Left.mov`, `Center.mov`, `Right.mov` | All three directions are required. |
| Numeric suffix | `Wall_01.exr`, `Wall_2.exr`, `Wall_10.exr` | At least two distinct numbers with a shared prefix, sorted numerically. |

**Expected VPs** is the number of views that make up one panorama. Auto detects gaps between explicit viewport numbers, but it cannot tell whether the final view is missing. If every frame needs four views, select **4** to catch that case. Ambiguous names, duplicate positions and incomplete sets are flagged.

For frame sequences, include a viewport ID or a direction before the frame number. If each file is already a complete frame, use **EXR sequence** so the number is read as time.

For example, `Stage.Node1VP_0.0042.exr` and `Stage.Node2VP_0.0042.exr` belong to the same shot and frame. `Node_01_VP_0` also works. Set **Expected VPs** to the total across all nodes if you know it. Two nodes with two views each means **4**.

## Correct a stitch by hand

1. In **Image processing**, **MOV viewports** or **EXR viewports**, expand a folder or job to see its files.
2. Drag a file or a whole job onto another job. The target's files come first. You can also select rows with **Ctrl** or **Shift** and click **Join** (**Ctrl+G**). To import additional files directly into a job, drop them onto its row from File Explorer. Drop on empty space for automatic grouping.
3. Look for **Manual** in the queue. Drag files within the job or reorder the preview thumbnails. A manual edit applies to that job. Changing the order on an automatically detected set still updates the shot.
4. Use **Ctrl+Z** to undo the latest join, or select a manual job and choose **More → Auto-group selected** to group its files by name again.

Grouping changes only the queue. Manual selections survive refresh and restart. The app still checks the expected count, media compatibility and frame continuity. Join one frame at a time for EXR movies. Folder watch uses automatic grouping.

## Export and review

- **Color and alpha** · OpenColorIO controls previews and converted outputs. Stitched EXR channels retain their original precision. JPEG drops alpha. PNG and TIFF can retain it.
- **ProRes** · Choose 422 Proxy, LT, 422, HQ, 4444 or 4444 XQ. Use even dimensions and a 4444 profile for transparency.
- **NotchLC** · This independent encoder is experimental. Both dimensions must be multiples of four. The app decodes each completed output with FFmpeg before saving it. Verify a short clip on your target player before production use.
- **Queue controls** · Pause at a frame or file boundary, resume, stop or retry failed outputs. An interrupted movie starts over on the next run.
- **Watch folder** · Choose an exact viewport count for image or MOV viewport jobs. The app waits for 30 seconds of stable file sizes and timestamps before processing a set.
- **Review PDF** · Combine merged stills with optional overhead views. Keep the `_merged` suffix for automatic discovery.

Hover over a control or press **F1** for help. See the [user guide](README.txt) for frame ranges, filename tokens and queue settings.

## Build on Windows

Install 64-bit Python 3.14 with Tk, pip and the Python launcher, plus Git and [Git LFS](https://git-lfs.com/). Use a Git clone so the bundled video tools are available.

```powershell
git lfs install
git clone https://github.com/Matty3D/nDisplayRenderManager.git
cd nDisplayRenderManager
git lfs pull
.\build.cmd
```

The build script creates a local virtual environment, installs the pinned dependencies and runs PyInstaller. The standalone executable is `dist\nDisplay Render Manager.exe`. After setup you can also run the app from source.

```powershell
.\.venv\Scripts\python.exe portable.py
```

If a build reports a missing bundled tool, run `git lfs pull` and confirm that both files in `bin` are full executables.

## Source guide

| Area | Files |
| --- | --- |
| Startup, tabs and help | [portable.py](portable.py), [studio.py](studio.py), [tooltips.py](tooltips.py) |
| Input grouping and output names | [viewports.py](viewports.py), [grouping.py](grouping.py), [planning.py](planning.py) |
| Queue, watch mode and execution | [batch_queue.py](batch_queue.py), [manager_tools.py](manager_tools.py), [preflight.py](preflight.py), [runner.py](runner.py) |
| Stills, color and video | [stitcher.py](stitcher.py), [media.py](media.py), [video_stitcher.py](video_stitcher.py), [notch_encoder.py](notch_encoder.py) |
| Preview and review PDF | [preview.py](preview.py), [review.py](review.py) |

Preferences, queue paths and manual viewport order are stored locally in `%APPDATA%\EXR Stitcher`. Queue entries reference the original media. Keep those settings and your render folders outside the repository.

## License and bundled software

See the project’s [GNU GPL v3 license](LICENSE). The Windows FFmpeg and FFprobe binaries in `bin` are tracked with Git LFS. Their [build notes and source reference](bin/README.txt) and [license](bin/LICENSE) accompany the tools.
