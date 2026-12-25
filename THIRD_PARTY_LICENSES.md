# Third-Party Licenses

PlotterSlicer is licensed under the GNU General Public License v3.0 (see `LICENSE`).
All direct Python dependencies listed in `requirements.txt` are GPLv3-compatible:

| Package | License | GPLv3 Compatible | Project URL |
| --- | --- | --- | --- |
| `PySide6` (and `shiboken6`, `PySide6_Essentials`, `PySide6_Addons`) | LGPLv3 / GPLv3 | Yes | https://wiki.qt.io/Qt_for_Python |
| `svgelements` | MIT | Yes | https://github.com/meerk40t/svgelements |
| `pyserial` | BSD-3-Clause | Yes | https://github.com/pyserial/pyserial |
| `opencv-python-headless` | Apache-2.0 | Yes | https://github.com/opencv/opencv-python |
| `numpy` | BSD-3-Clause | Yes | https://numpy.org/ |
| `shapely` | BSD-3-Clause | Yes | https://github.com/shapely/shapely |
| `Pillow` | MIT-CMU (HPND) | Yes | https://python-pillow.org/ |
| `potrace` (CLI) | GPL-2.0-or-later | Yes | https://potrace.sourceforge.net/ |
| `onnxruntime` | MIT | Yes | https://onnxruntime.ai/ |
| `informative-drawings-line-art-onnx` (model weights, downloaded at runtime) | MIT | Yes | https://huggingface.co/rocca/informative-drawings-line-art-onnx |
| `U2-Net (u2netp.onnx)` (salient object detection weights, downloaded at runtime) | Apache-2.0 | Yes | https://github.com/xuebinqin/U-2-Net |

Note: `opencv-python-headless` is used instead of `opencv-python` to avoid Qt GUI plugin conflicts with `PySide6` on Linux while providing full OpenCV image processing support.
