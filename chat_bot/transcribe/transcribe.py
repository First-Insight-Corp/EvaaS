import os
import shutil
import tempfile

from django.conf import settings
from django.http import JsonResponse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from groq import Groq

from dotenv import load_dotenv
from chat_bot.Helper.url_fetch_limits import download_limited, transcript_rate_limited

load_dotenv()
client = Groq(api_key=os.getenv("GROQ_TRANSCRIBE_API_KEY", ""))


def _visitor_id(request) -> str:
    auth = getattr(request, "auth", None)
    if auth is not None:
        try:
            vid = auth.get("visitor_id")
            if vid:
                return str(vid)
        except Exception:
            pass
    return str(getattr(getattr(request, "user", None), "id", "") or "anon")


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def generate_transcript(request):
    folder_path = None
    try:
        # visitor_id is remintable — throttle by visitor and client IP atomically.
        if transcript_rate_limited(_visitor_id(request), request=request):
            return JsonResponse(
                {"error": "Transcription rate limit exceeded. Try again shortly."},
                status=429,
            )

        audio_link = request.POST.get("audio_link") or (
            request.data.get("audio_link") if hasattr(request, "data") else None
        )
        if not audio_link:
            return JsonResponse({"error": "No audio link provided"}, status=400)

        try:
            audio_bytes = download_limited(audio_link)
        except ValueError as e:
            return JsonResponse({"error": str(e)}, status=400)
        except Exception:
            return JsonResponse({"error": "Failed to download audio file"}, status=400)

        folder_name = "audio"
        folder_path = os.path.join(settings.MEDIA_ROOT, folder_name)
        os.makedirs(folder_path, exist_ok=True)

        # Unique path per request — avoid clobbering concurrent uploads.
        fd, file_path = tempfile.mkstemp(suffix=".mp3", dir=folder_path)
        os.close(fd)
        with open(file_path, "wb") as f:
            f.write(audio_bytes)

        with open(file_path, "rb") as audio_file:
            transcript = client.audio.transcriptions.create(
                model="whisper-large-v3",
                file=audio_file,
                temperature=0.2,
                language="en",
            )
            return JsonResponse(
                {
                    "transcribed_text": transcript.text,
                    "status": "transcribed successfully",
                }
            )

    except Exception as e:
        return JsonResponse(
            {"status": "transcription failed", "error": str(e)}, status=500
        )
    finally:
        if folder_path and os.path.exists(folder_path):
            try:
                shutil.rmtree(folder_path)
            except Exception:
                pass
