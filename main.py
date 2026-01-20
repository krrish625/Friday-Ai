import speech_recognition as sr
import webbrowser
import pyttsx3
import musicLibrary
import requests
from openai import OpenAI
from gtts import gTTS
import pygame
import os
import tempfile
import datetime
import urllib.parse

# Load .env if present
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Debug: print if OPENAI_API_KEY is loaded
import sys
if not os.environ.get("OPENAI_API_KEY"):
    print("[FridayAI] ERROR: OPENAI_API_KEY not loaded from .env! Check .env file and restart VS Code/terminal.", file=sys.stderr)
else:
    print("[FridayAI] OPENAI_API_KEY loaded from .env.")

# pip install pocketsphinx
recognizer = sr.Recognizer()
engine = pyttsx3.init()


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    return value if value else default


def _is_truthy(value: str | None) -> bool:
    if not value:
        return False
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _friday_mode() -> str:
    return (_env("FRIDAY_MODE", "assistant") or "assistant").strip().lower()


def _friday_fallback() -> str:
    raw = (_env("FRIDAY_FALLBACK") or "").strip().lower()
    if raw:
        return raw
    # default: if OpenAI key exists, talk like chat; otherwise search
    return "ai" if _env("OPENAI_API_KEY") else "search"


def _get_mic_device_index():
    mic_env = _env("MIC_DEVICE_INDEX")
    if not mic_env:
        return None
    try:
        return int(mic_env)
    except ValueError:
        return None


def _safe_listen_and_recognize(recognizer: sr.Recognizer, mic: sr.Microphone, *, timeout: float, phrase_time_limit: float) -> str | None:
    try:
        with mic as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.4)
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
        return recognizer.recognize_google(audio)
    except (sr.WaitTimeoutError, sr.UnknownValueError):
        return None


def _wikipedia_summary(query: str) -> str | None:
    q = query.strip()
    if not q:
        return None

    try:
        url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(q)
        r = requests.get(url, timeout=10, headers={"User-Agent": "FridayAI/1.0"})
        if r.status_code != 200:
            return None
        data = r.json()
        extract = data.get("extract")
        if not extract:
            return None
        # Keep it short for voice
        return extract.split("\n", 1)[0]
    except requests.RequestException:
        return None


def _weather_for_city(city: str) -> str | None:
    name = city.strip()
    if not name:
        return None

    try:
        geo = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": name, "count": 1, "language": "en", "format": "json"},
            timeout=10,
        )
        if geo.status_code != 200:
            return None
        geo_data = geo.json()
        results = geo_data.get("results") or []
        if not results:
            return None

        place = results[0]
        lat = place.get("latitude")
        lon = place.get("longitude")
        resolved_name = place.get("name")
        country = place.get("country")
        if lat is None or lon is None:
            return None

        wx = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,wind_speed_10m",
                "timezone": "auto",
            },
            timeout=10,
        )
        if wx.status_code != 200:
            return None
        wx_data = wx.json()
        current = wx_data.get("current") or {}
        temp = current.get("temperature_2m")
        wind = current.get("wind_speed_10m")
        if temp is None:
            return None

        location = resolved_name or name
        if country:
            location = f"{location}, {country}"
        if wind is None:
            return f"Current temperature in {location} is {temp} degrees."
        return f"Current temperature in {location} is {temp} degrees, wind speed {wind}."
    except requests.RequestException:
        return None


def _open_web_search(query: str) -> None:
    q = query.strip()
    if not q:
        speak("What should I search for?")
        return
    url = "https://www.google.com/search?q=" + urllib.parse.quote(q)
    speak(f"Searching for {q}")
    webbrowser.open(url)


def _try_open_site_or_search(text: str) -> bool:
    """Handles: open google / open instagram / open <domain> (does NOT auto-search arbitrary text)."""
    t = text.strip()
    if not t.lower().startswith("open "):
        return False

    target = t[5:].strip()
    if not target:
        speak("What should I open?")
        return True

    known = {
        "google": "https://google.com",
        "facebook": "https://facebook.com",
        "youtube": "https://youtube.com",
        "linkedin": "https://linkedin.com",
        "instagram": "https://instagram.com",
    }
    key = target.lower()
    if key in known:
        webbrowser.open(known[key])
        return True

    # If the user says "open example.com" treat it as a URL.
    if "." in target and " " not in target:
        url = target
        if not (url.startswith("http://") or url.startswith("https://")):
            url = "https://" + url
        webbrowser.open(url)
        return True

    speak("I can open websites if you say the domain, like open youtube.com. For web search, say search followed by your query.")
    return True

def speak_old(text):
    engine.say(text)
    engine.runAndWait()

def speak(text):
    try:
        tts = gTTS(text)
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
        tmp_path = tmp.name
        tmp.close()
        tts.save(tmp_path)

        if not pygame.mixer.get_init():
            pygame.mixer.init()

        pygame.mixer.music.load(tmp_path)
        pygame.mixer.music.play()

        while pygame.mixer.music.get_busy():
            pygame.time.Clock().tick(10)

        pygame.mixer.music.unload()
        os.remove(tmp_path)
    except Exception:
        # Fallback to offline TTS when gTTS/network/audio fails
        speak_old(text)

def aiProcess(command, *, messages=None):
    api_key = _env("OPENAI_API_KEY")
    if not api_key:
        return "OPENAI_API_KEY is not set. Please set it in your environment."

    client = OpenAI(api_key=api_key)

    if messages is None:
        messages = [
            {
                "role": "system",
                "content": "You are a virtual assistant named Friday. Be helpful, concise, and conversational. Keep responses short for voice.",
            },
            {"role": "user", "content": command},
        ]
    else:
        messages.append({"role": "user", "content": command})

    completion = client.chat.completions.create(
        model="gpt-3.5-turbo",
        messages=messages,
    )

    reply = completion.choices[0].message.content
    messages.append({"role": "assistant", "content": reply})
    return reply

def processCommand(c):
    c_lower = c.lower().strip()

    # Generic open handler (covers more than hard-coded sites)
    if _try_open_site_or_search(c):
        return

    if c_lower.startswith("play"):
        parts = c_lower.split()
        if len(parts) < 2:
            speak("Which song should I play?")
            return

        song = parts[1]
        link = musicLibrary.music.get(song)
        if not link:
            speak(f"I don't have {song} in your library.")
            return

        webbrowser.open(link)

    elif "news" in c_lower:
        news_key = _env("NEWSAPI_KEY")
        if not news_key:
            speak("NEWSAPI_KEY is not set. Please set it in your environment.")
            return

        try:
            r = requests.get(
                "https://newsapi.org/v2/top-headlines",
                params={"country": "in", "pageSize": 5, "apiKey": news_key},
                timeout=10,
            )
        except requests.RequestException:
            speak("Sorry, I couldn't reach the news service.")
            return

        if r.status_code != 200:
            speak("Sorry, I couldn't fetch the news right now.")
            return

        data = r.json()
        articles = data.get("articles", [])
        if not articles:
            speak("No headlines found.")
            return

        for article in articles:
            title = article.get("title")
            if title:
                speak(title)

    elif "time" in c_lower or "date" in c_lower:
        now = datetime.datetime.now()
        speak(now.strftime("%A, %d %B %Y. %I:%M %p"))

    elif c_lower.startswith("search "):
        query = c.strip()[7:].strip()
        _open_web_search(query)

    elif c_lower.startswith("who is ") or c_lower.startswith("what is "):
        topic = c.split(" ", 2)[2] if len(c.split(" ", 2)) == 3 else ""
        summary = _wikipedia_summary(topic)
        if summary:
            speak(summary)
        else:
            speak("Sorry, I couldn't find a quick answer.")

    elif c_lower.startswith("weather"):
        # Examples: "weather delhi" or just "weather"
        city = c.strip()[7:].strip()
        if not city:
            speak("Which city?")
            return
        report = _weather_for_city(city)
        if report:
            speak(report)
        else:
            speak("Sorry, I couldn't fetch the weather.")

    else:
        # Fallback behavior:
        # - Prefer AI replies when configured and key is available.
        # - Otherwise, only search when fallback is set to 'search'.
        fallback = _friday_fallback()
        if fallback == "ai":
            if not _env("OPENAI_API_KEY"):
                speak("OPENAI_API_KEY is not set. Set it to enable chat replies.")
                return
            output = aiProcess(c)
            speak(output)
            return

        if fallback == "search":
            _open_web_search(c)
            return

        speak("Tell me what you want to do. For search, say: search <your query>.")





if __name__ == "__main__":
    speak("Initializing Friday....")

    paused = False
    chat_messages = None

    print(
        "Friday config:",
        f"mode={_friday_mode()}",
        f"always_on={_is_truthy(_env('FRIDAY_ALWAYS_ON'))}",
        f"fallback={_friday_fallback()}",
        f"openai_key={'set' if _env('OPENAI_API_KEY') else 'NOT set'}",
        f"mic_device_index={_get_mic_device_index()}",
        sep=" | ",
    )

    paused = False
    if _is_truthy(_env("FRIDAY_ALWAYS_ON")):
        speak("Always listening mode enabled.")

    while True:
        # Listen for the wake word "Friday"
        # obtain audio from the microphone
        r = sr.Recognizer()
        r.pause_threshold = 0.8
        r.dynamic_energy_threshold = True
         
        print("recognizing...")
        try:
            mode = _friday_mode()
            always_on = _is_truthy(_env("FRIDAY_ALWAYS_ON"))
            mic_index = _get_mic_device_index()
            mic = sr.Microphone(device_index=mic_index)

            if always_on:
                if paused:
                    print("Paused... (say 'resume' to continue)")
                    command = _safe_listen_and_recognize(r, mic, timeout=10, phrase_time_limit=4)
                    if not command:
                        continue
                    cmd_lower = command.strip().lower()
                    if cmd_lower in {"resume", "continue", "start"}:
                        paused = False
                        speak("Resumed")
                    continue

                print("Listening... (always on)")
                command = _safe_listen_and_recognize(r, mic, timeout=12, phrase_time_limit=10)
                if not command:
                    continue
                print(f"[FridayAI] Voice command received: {command}")
                cmd_lower = command.strip().lower()
                if cmd_lower in {"stop", "sleep", "exit", "quit"}:
                    speak("Okay")
                    break
                if cmd_lower in {"pause", "hold on", "wait"}:
                    paused = True
                    speak("Paused")
                    continue

                if mode == "chat":
                    if chat_messages is None:
                        chat_messages = [
                            {
                                "role": "system",
                                "content": "You are Friday. Talk like ChatGPT but keep it short and clear for voice.",
                            }
                        ]
                    reply = aiProcess(command, messages=chat_messages)
                    speak(reply)
                else:
                    processCommand(command)
                continue

            print("Listening...")
            word = _safe_listen_and_recognize(r, mic, timeout=6, phrase_time_limit=2.5)
            if word:
                print(f"Heard wake candidate: {word}")

            if word and word.strip().lower() == "friday":
                speak("Ya")
                # Conversation mode: keep taking commands until user says stop/sleep
                if mode == "chat" and chat_messages is None:
                    chat_messages = [
                        {
                            "role": "system",
                            "content": "You are Friday. Talk like ChatGPT but keep it short and clear for voice.",
                        }
                    ]
                while True:
                    print("Friday Active... (say 'stop' to exit)")
                    command = _safe_listen_and_recognize(r, mic, timeout=10, phrase_time_limit=8)
                    if not command:
                        continue
                    print(f"[FridayAI] Voice command received: {command}")
                    cmd_lower = command.strip().lower()
                    if cmd_lower in {"stop", "sleep", "exit", "quit"}:
                        speak("Okay")
                        break
                    # In chat mode, behave like ChatGPT voice conversation.
                    if mode == "chat":
                        reply = aiProcess(command, messages=chat_messages)
                        speak(reply)
                    else:
                        processCommand(command)


        except sr.WaitTimeoutError:
            # no speech detected in time
            continue
        except sr.UnknownValueError:
            # speech was unintelligible
            continue
        except KeyboardInterrupt:
            print("Exiting...")
            break
        except sr.RequestError as e:
            print("Speech recognition request failed; {0}".format(e))
        except Exception as e:
            print("Error; {0}".format(e))


