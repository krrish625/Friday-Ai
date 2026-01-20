import sys
import importlib.util

print("python:", sys.version)

sr_spec = importlib.util.find_spec("speech_recognition")
print("speech_recognition installed:", bool(sr_spec))
if not sr_spec:
    raise SystemExit("Install: pip install SpeechRecognition")

import speech_recognition as sr
print("speech_recognition version:", getattr(sr, "__version__", "(unknown)"))

pyaudio_spec = importlib.util.find_spec("pyaudio")
print("pyaudio installed:", bool(pyaudio_spec))
if not pyaudio_spec:
    print("NOTE: Microphone input usually requires PyAudio on Windows.")

try:
    names = sr.Microphone.list_microphone_names()
    print("microphones:")
    for idx, name in enumerate(names):
        print(f"  {idx}: {name}")
except Exception as e:
    print("ERROR listing microphones:", type(e).__name__, e)

print("\nIf mic list is empty or errors: check Windows Settings > Privacy > Microphone, and install PyAudio.")
