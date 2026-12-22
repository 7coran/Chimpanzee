"""Every test runs on a throwaway home folder, never on your own settings and clips."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["REELSTUDIO_HOME"] = tempfile.mkdtemp()
os.environ["APPDATA"] = tempfile.mkdtemp()             # Chat TTS keeps its settings here
