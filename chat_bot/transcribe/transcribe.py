import os
import shutil
import requests
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.conf import settings
from groq import Groq

from dotenv import load_dotenv
load_dotenv()
client = Groq(api_key=os.getenv("GROQ_TRANSCRIBE_API_KEY", ""))

@csrf_exempt
def generate_transcript(request):
    folder_path = None
    try:
        if request.method != 'POST':
            return JsonResponse({'error': 'Invalid request method'}, status=400)

        audio_link = request.POST.get('audio_link')
        if not audio_link:
            return JsonResponse({'error': 'No audio link provided'}, status=400)

        print("::::::::::::::: audio link received ::::::::::::::::::::::::::")

        # Download the audio file
        response = requests.get(audio_link, stream=True)
        if response.status_code != 200:
            return JsonResponse({'error': 'Failed to download audio file'}, status=400)

        folder_name = "audio"
        folder_path = os.path.join(settings.MEDIA_ROOT, folder_name)
        os.makedirs(folder_path, exist_ok=True)

        file_path = os.path.join(folder_path, "audio.mp3")
        with open(file_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=1024):
                f.write(chunk)

        # Initialize the client
        with open(file_path, 'rb') as audio_file:
            transcript = client.audio.transcriptions.create(
                model="whisper-large-v3",
                file=audio_file,
                temperature=0.2,
                language='en'
            )

            transcript_text = transcript.text
            print(transcript_text)
            return JsonResponse({'transcribed_text': transcript_text, 'status': 'transcribed successfully'})

    except Exception as e:
        return JsonResponse({'status': 'transcription failed', 'error': str(e)}, status=500)
    finally:
        if folder_path and os.path.exists(folder_path):
            try:
                shutil.rmtree(folder_path)
                print('Folder removed')
            except Exception as e:
                print(f'Unable to remove folder: {str(e)}')
