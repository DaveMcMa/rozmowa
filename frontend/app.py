import gradio as gr
import boto3
import base64
from botocore.exceptions import ClientError
import tempfile
import os
import requests
from typing import List, Dict
import json

# HPE Theme
hpe_theme = gr.themes.Soft(primary_hue="emerald")

# Read and encode logo
with open("logo.png", "rb") as f:
    logo_data = base64.b64encode(f.read()).decode("utf-8")

# S3 Configuration
S3_ENDPOINT = "<YOUR-S3-ENDPOINT>"

# Read default values from environment variables
DEFAULT_WHISPER_URL = os.getenv('WHISPER_URL', '')
DEFAULT_WHISPER_TOKEN = os.getenv('WHISPER_TOKEN', '')
DEFAULT_PYANNOTE_URL = os.getenv('PYANNOTE_URL', '')
DEFAULT_PYANNOTE_TOKEN = os.getenv('PYANNOTE_TOKEN', '')
DEFAULT_BIELIK_URL = os.getenv('BIELIK_URL', '')
DEFAULT_BIELIK_TOKEN = os.getenv('BIELIK_TOKEN', '')
DEFAULT_S3_ACCESS_KEY = os.getenv('S3_ACCESS_KEY', '')
DEFAULT_S3_BUCKET_NAME = os.getenv('S3_BUCKET_NAME', 'audio-processed')
DEFAULT_S3_SSL_ENABLED = os.getenv('S3_SSL_ENABLED', 'false').lower() == 'true'

# Global variable to store current audio file path
current_audio_path = None

def test_whisper_endpoint(whisper_url, whisper_token):
    """Test Whisper service endpoint"""
    if not whisper_url or not whisper_token:
        return "Please enter both URL and token"
    
    try:
        # Try different possible health endpoints
        headers = {"Authorization": f"Bearer {whisper_token}"}
        test_endpoints = ["/health", "/", "/docs", "/transcribe"]
        
        for endpoint in test_endpoints:
            try:
                response = requests.get(f"{whisper_url.rstrip('/')}{endpoint}", 
                                      headers=headers, timeout=10)
                if response.status_code in [200, 405, 422]:  # 405=method not allowed, 422=validation error (good signs)
                    return f"Whisper endpoint is reachable (status: {response.status_code})"
            except:
                continue
                
        return "Cannot reach Whisper endpoint - check URL and token"
        
    except Exception as e:
        return f"Whisper test error: {str(e)}"

def test_pyannote_endpoint(pyannote_url, pyannote_token):
    """Test Pyannote service endpoint"""
    if not pyannote_url or not pyannote_token:
        return "Please enter both URL and token"
    
    try:
        # Try different possible endpoints
        headers = {"Authorization": f"Bearer {pyannote_token}"}
        test_endpoints = ["/health", "/", "/docs", "/diarize_audio"]
        
        for endpoint in test_endpoints:
            try:
                response = requests.get(f"{pyannote_url.rstrip('/')}{endpoint}", 
                                      headers=headers, timeout=10)
                if response.status_code in [200, 405, 422]:
                    return f"Pyannote endpoint is reachable (status: {response.status_code})"
            except:
                continue
                
        return "Cannot reach Pyannote endpoint - check URL and token"
        
    except Exception as e:
        return f"Pyannote test error: {str(e)}"

def test_bielik_endpoint(bielik_url, bielik_token):
    """Test Bielik service endpoint"""
    if not bielik_url or not bielik_token:
        return "Please enter both URL and token"
    
    try:
        # Try different possible endpoints for chat completion API
        headers = {"Authorization": f"Bearer {bielik_token}"}
        test_endpoints = ["/health", "/", "/docs", "/v1/chat/completions"]
        
        for endpoint in test_endpoints:
            try:
                response = requests.get(f"{bielik_url.rstrip('/')}{endpoint}", 
                                      headers=headers, timeout=10)
                if response.status_code in [200, 405, 422]:
                    return f"Bielik endpoint is reachable (status: {response.status_code})"
            except:
                continue
                
        return "Cannot reach Bielik endpoint - check URL and token"
        
    except Exception as e:
        return f"Bielik test error: {str(e)}"

def test_s3_connection(access_key, bucket_name, ssl_enabled):
    """Test S3 connection"""
    if not access_key or not bucket_name:
        return "Please enter access key and bucket name"
    
    try:
        s3 = boto3.client(
            "s3",
            aws_access_key_id=access_key,
            aws_secret_access_key="s3",
            endpoint_url=S3_ENDPOINT,
            use_ssl=ssl_enabled,
            verify=False
        )
        
        response = s3.list_objects_v2(Bucket=bucket_name, MaxKeys=1)
        return f"S3 connection successful to bucket '{bucket_name}'"
        
    except Exception as e:
        return f"S3 connection failed: {str(e)}"

def list_s3_files(access_key, bucket_name, ssl_enabled):
    """List audio files in S3 bucket and return files + status"""
    try:
        s3 = boto3.client(
            "s3",
            aws_access_key_id=access_key,
            aws_secret_access_key="s3",
            endpoint_url=S3_ENDPOINT,
            use_ssl=ssl_enabled,
            verify=False
        )
        
        response = s3.list_objects_v2(Bucket=bucket_name)
        
        if 'Contents' not in response:
            return gr.update(choices=[]), "No files found in bucket"
        
        # Filter for audio files
        audio_extensions = ['.wav', '.mp3', '.m4a', '.flac', '.aac']
        audio_files = []
        
        for obj in response['Contents']:
            file_key = obj['Key']
            if any(file_key.lower().endswith(ext) for ext in audio_extensions):
                size_mb = round(obj['Size'] / (1024*1024), 2)
                modified = obj['LastModified'].strftime('%Y-%m-%d %H:%M')
                audio_files.append(f"{file_key} ({size_mb}MB, {modified})")
        
        if not audio_files:
            return gr.update(choices=[]), "No audio files found in bucket"
            
        return gr.update(choices=audio_files), f"Found {len(audio_files)} audio files"
        
    except Exception as e:
        return gr.update(choices=[]), f"Error: {str(e)}"

def download_s3_file_for_player(access_key, bucket_name, ssl_enabled, selected_file):
    """Download S3 file temporarily for audio player"""
    global current_audio_path
    
    if not selected_file:
        current_audio_path = None
        return None
    
    try:
        # Extract file key from dropdown selection
        file_key = selected_file.split(' (')[0]
        
        s3 = boto3.client(
            "s3",
            aws_access_key_id=access_key,
            aws_secret_access_key="s3",
            endpoint_url=S3_ENDPOINT,
            use_ssl=ssl_enabled,
            verify=False
        )
        
        # Create temp file path
        temp_dir = tempfile.gettempdir()
        file_name = os.path.basename(file_key)
        temp_path = os.path.join(temp_dir, file_name)
        
        # Download file
        s3.download_file(bucket_name, file_key, temp_path)
        current_audio_path = temp_path
        
        return temp_path
        
    except Exception as e:
        print(f"Download error: {e}")
        current_audio_path = None
        return None

def handle_manual_upload(uploaded_file):
    """Handle manually uploaded audio file"""
    global current_audio_path
    
    if uploaded_file is not None:
        current_audio_path = uploaded_file
        return uploaded_file
    
    current_audio_path = None
    return None

def align_speakers_with_transcript(whisper_words: List[Dict], speaker_segments: List[Dict]) -> List[Dict]:
    """Align speaker diarization with word-level timestamps"""
    aligned_conversation = []
    
    for word_data in whisper_words:
        word_start = word_data['start']
        word_end = word_data['end']
        word_text = word_data['word']
        
        # Find which speaker was talking during this word
        speaker = find_speaker_for_word(word_start, word_end, speaker_segments)
        
        aligned_conversation.append({
            'word': word_text,
            'start': word_start,
            'end': word_end,
            'speaker': speaker
        })
    
    return aligned_conversation

def find_speaker_for_word(word_start: float, word_end: float, speaker_segments: List[Dict]) -> str:
    """Find which speaker was dominant during this word's timeframe"""
    word_midpoint = (word_start + word_end) / 2
    
    for segment in speaker_segments:
        if segment['start_time'] <= word_midpoint <= segment['end_time']:
            return segment['speaker']
    
    # If no exact match, find closest segment
    closest_segment = min(speaker_segments, 
                         key=lambda s: min(abs(s['start_time'] - word_midpoint), 
                                          abs(s['end_time'] - word_midpoint)))
    return closest_segment['speaker']

def format_conversation(aligned_words: List[Dict]) -> str:
    """Format aligned words into readable conversation"""
    if not aligned_words:
        return ""
    
    conversation_lines = []
    current_speaker = aligned_words[0]['speaker']
    current_words = [aligned_words[0]['word']]
    
    for word_data in aligned_words[1:]:
        if word_data['speaker'] == current_speaker:
            current_words.append(word_data['word'])
        else:
            # Speaker changed, finalize current line
            speaker_name = current_speaker.replace('SPEAKER_SPEAKER_', 'Speaker ')
            line = f"{speaker_name}: {''.join(current_words)}"
            conversation_lines.append(line)
            
            # Start new speaker line
            current_speaker = word_data['speaker']
            current_words = [word_data['word']]
    
    # Add final line
    speaker_name = current_speaker.replace('SPEAKER_SPEAKER_', 'Speaker ')
    line = f"{speaker_name}: {''.join(current_words)}"
    conversation_lines.append(line)
    
    return '\n\n'.join(conversation_lines)

def process_conversation(audio_file_path, whisper_url, whisper_token, pyannote_url, pyannote_token, language):
    """Complete pipeline: audio file -> speaker-labeled conversation text"""
    try:
        if not audio_file_path or not os.path.exists(audio_file_path):
            return "No audio file selected or file not found"
        
        # Read and encode audio file
        with open(audio_file_path, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode()
        
        # Step 1: Get word-level transcription with timestamps
        whisper_payload = {
            "audio_file": audio_b64,
            "language": language,
            "response_format": "verbose_json"
        }
        whisper_headers = {"Authorization": f"Bearer {whisper_token}"}
        
        whisper_response = requests.post(f"{whisper_url}/transcribe", 
                                       json=whisper_payload, 
                                       headers=whisper_headers)
        
        if whisper_response.status_code != 200:
            return f"Whisper transcription error: {whisper_response.text}"
        
        whisper_data = whisper_response.json()
        words = whisper_data.get('words', [])
        
        if not words:
            return "No words found in transcription"
        
        # Step 2: Get speaker diarization
        pyannote_headers = {"Authorization": f"Bearer {pyannote_token}"}
        
        with open(audio_file_path, "rb") as f:
            files = {"upload_file": f}
            pyannote_response = requests.post(f"{pyannote_url}/diarize_audio", 
                                            files=files, 
                                            headers=pyannote_headers)
        
        if pyannote_response.status_code != 200:
            return f"Speaker diarization error: {pyannote_response.text}"
        
        diarization_data = pyannote_response.json()
        speaker_segments = diarization_data.get('segments', [])
        
        if not speaker_segments:
            return "No speaker segments found"
        
        # Step 3: Align speakers with words
        aligned_words = align_speakers_with_transcript(words, speaker_segments)
        
        # Step 4: Format as conversation
        conversation_text = format_conversation(aligned_words)
        
        return conversation_text
        
    except Exception as e:
        return f"Error processing conversation: {str(e)}"

def generate_conversation_script(whisper_url, whisper_token, pyannote_url, pyannote_token, language):
    """Process the selected audio file and generate conversation script"""
    global current_audio_path
    
    if not current_audio_path:
        return "No audio file selected. Please select a file from S3 or upload one."
    
    if not whisper_url or not whisper_token:
        return "Please configure Whisper model endpoint and token in the About tab."
    
    if not pyannote_url or not pyannote_token:
        return "Please configure Pyannote model endpoint and token in the About tab."
    
    # Process the audio file using the global path
    conversation_script = process_conversation(
        current_audio_path, whisper_url, whisper_token, 
        pyannote_url, pyannote_token, language
    )
    
    return conversation_script

def generate_summary_report(conversation_text, bielik_url, bielik_token):
    """Generate conversation summary using Bielik model with correct OpenAI-compatible endpoint"""
    if not conversation_text or conversation_text.strip() == "":
        return "No conversation to summarize. Please generate a conversation script first."
    
    if not bielik_url or not bielik_token:
        return "Please configure Bielik model endpoint and token in the About tab."
    
    try:
        # Create Polish prompt for Bielik (similar to the sample code)
        prompt = f"""Przeanalizuj poniższą rozmowę i przygotuj szczegółowe podsumowanie w następujących sekcjach:

### Podsumowanie
Krótkie podsumowanie głównych tematów i decyzji podjętych w rozmowie

### Atmosfera rozmowy
Opis tonu, nastroju i charakteru interakcji między rozmówcami

### Działania następcze
Lista konkretnych działań, zobowiązań lub następnych kroków wynikających z rozmowy

### Wnioski końcowe
Końcowe wnioski i kluczowe punkty do zapamiętania

Rozmowa do analizy:
{conversation_text}"""

        # Use the correct OpenAI-compatible chat completions endpoint
        bielik_headers = {
            "Authorization": f"Bearer {bielik_token}", 
            "Content-Type": "application/json"
        }
        
        bielik_payload = {
            "model": "speakleash--Bielik-11B-v2.3-Instruct",
            "messages": [
                {
                    "role": "user", 
                    "content": prompt
                }
            ],
            "max_tokens": 1000,
            "temperature": 0.3
        }
        
        # Call the correct endpoint: /v1/chat/completions
        bielik_response = requests.post(
            f"{bielik_url.rstrip('/')}/v1/chat/completions", 
            json=bielik_payload, 
            headers=bielik_headers,
            timeout=60
        )
        
        if bielik_response.status_code != 200:
            return f"Bielik summarization error: {bielik_response.text}"
        
        bielik_data = bielik_response.json()
        
        # Extract the response from the correct OpenAI-compatible structure
        if 'choices' in bielik_data and len(bielik_data['choices']) > 0:
            summary = bielik_data['choices'][0]['message']['content']
        else:
            # Fallback to older structure if needed
            summary = bielik_data.get('generated_text', bielik_data.get('text', ''))
        
        if not summary:
            return "No summary generated by Bielik model"
        
        return summary
        
    except Exception as e:
        return f"Error generating summary: {str(e)}"

def download_report(summary_text, conversation_text):
    """Create downloadable file with both conversation script and summary"""
    if (not summary_text or summary_text.strip() == "") and (not conversation_text or conversation_text.strip() == ""):
        return None
    
    try:
        # Create temporary file
        temp_dir = tempfile.gettempdir()
        temp_file = os.path.join(temp_dir, "conversation_report.txt")
        
        with open(temp_file, 'w', encoding='utf-8') as f:
            f.write("RAPORT ROZMOWY - RozmowaAI\n")
            f.write("=" * 60 + "\n\n")
            
            # Add conversation script if available
            if conversation_text and conversation_text.strip():
                f.write("TRANSKRYPCJA ROZMOWY\n")
                f.write("-" * 30 + "\n\n")
                f.write(conversation_text)
                f.write("\n\n")
            
            # Add summary if available
            if summary_text and summary_text.strip():
                f.write("PODSUMOWANIE I ANALIZA\n")
                f.write("-" * 30 + "\n\n")
                f.write(summary_text)
                f.write("\n\n")
            
            f.write("=" * 60 + "\n")
            f.write("Wygenerowane przez RozmowaAI")
        
        return temp_file
        
    except Exception as e:
        print(f"Error creating report file: {str(e)}")
        return None

# Create the Gradio app
with gr.Blocks(title="RozmowaAI", theme=hpe_theme) as demo:
    gr.HTML(f"""
    <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 20px;">
        <img src="data:image/png;base64,{logo_data}" alt="Logo" 
             style="max-height: 60px; max-width: 60px; width: auto; height: auto; object-fit: contain;" />
        <h1 style="margin: 0;">RozmowaAI</h1>
    </div>
    """)
    
    gr.Markdown("## Service Desk Assistant powered by HPE Private Cloud AI")
    
    gr.HTML("""
    <hr style="border: none; height: 2px; background: linear-gradient(90deg, transparent, #059669, transparent); margin: 15px 0;">
    """)
    
    with gr.Tabs():
        # About Tab (moved to first position)
        with gr.Tab("About"):
            # App Description Section
            gr.Markdown("""
            ## About RozmowaAI
            
            RozmowaAI is an intelligent conversation processing assistant that transforms audio recordings into structured insights. The application uses advanced AI models to:

            - **Retrieve cleaned audio** securely from HPE Private Cloud AI S3-compatible storage
            - **Transcribe** cleaned audio files using Whisper speech-to-text technology
            - **Identify speakers** through Pyannote speaker diarization 
            - **Generate summaries** using the Bielik Polish language model
            - **Download summaries** as raw text files
           
            
            Upload audio files or select from your S3 bucket to automatically generate conversation transcripts and detailed analysis reports in Polish.
            """)
            
            # Separator line
            gr.HTML("""
            <hr style="border: none; height: 1px; background: linear-gradient(90deg, transparent, #059669, transparent); margin: 25px 0;">
            """)
            
            # Configuration Section
            gr.Markdown("### Configuration & Testing")
            
            with gr.Row():
                with gr.Column():
                    whisper_url = gr.Textbox(
                        label="Whisper Endpoint URL",
                        placeholder="https://your-whisper-service.com",
                        value=DEFAULT_WHISPER_URL
                    )
                    whisper_token = gr.Textbox(
                        label="Whisper Token",
                        type="password",
                        value=DEFAULT_WHISPER_TOKEN
                    )
                    test_whisper_btn = gr.Button("Test Whisper", variant="secondary", size="sm")
                    
                    pyannote_url = gr.Textbox(
                        label="Pyannote Endpoint URL",
                        placeholder="https://your-pyannote-service.com",
                        value=DEFAULT_PYANNOTE_URL
                    )
                    pyannote_token = gr.Textbox(
                        label="Pyannote Token",
                        type="password",
                        value=DEFAULT_PYANNOTE_TOKEN
                    )
                    test_pyannote_btn = gr.Button("Test Pyannote", variant="secondary", size="sm")
                
                with gr.Column():
                    bielik_url = gr.Textbox(
                        label="Bielik Endpoint URL",
                        placeholder="https://your-bielik-service.com",
                        value=DEFAULT_BIELIK_URL
                    )
                    bielik_token = gr.Textbox(
                        label="Bielik Token",
                        type="password",
                        value=DEFAULT_BIELIK_TOKEN
                    )
                    test_bielik_btn = gr.Button("Test Bielik", variant="secondary", size="sm")
                    
                    access_key = gr.Textbox(
                        label="Access Key (JWT Token)",
                        type="password",
                        info="*To get updated access key, run: <PATH-TO-YOUR-TOKEN-FILE>",
                        value=DEFAULT_S3_ACCESS_KEY
                    )
                    bucket_name = gr.Textbox(
                        label="Bucket Name",
                        value=DEFAULT_S3_BUCKET_NAME
                    )
                    ssl_enabled = gr.Checkbox(label="Use SSL", value=DEFAULT_S3_SSL_ENABLED)
                    test_s3_btn = gr.Button("Test S3", variant="secondary", size="sm")
            
            # Shared status box for all tests
            shared_status = gr.Textbox(label="Connection Status", interactive=False, lines=3)
        
        # Main Processing Tab
        with gr.Tab("AI Assistant"):
            with gr.Row():
                with gr.Column(scale=1):
                    gr.Markdown("### Select Audio File")
                    
                    file_dropdown = gr.Dropdown(
                        label="From S3 Bucket",
                        choices=[],
                        interactive=True
                    )
                    
                    list_btn = gr.Button("Refresh File List", variant="secondary", size="sm")
                    
                    gr.Markdown("**OR**")
                    
                    manual_upload = gr.File(
                        label="Upload Audio File",
                        file_types=[".wav", ".mp3", ".m4a", ".flac", ".aac"]
                    )
                    
                    language_main = gr.Dropdown(
                        label="Language",
                        choices=["pl", "en", "es", "fr", "de", "it"],
                        value="pl"
                    )
                    
                    with gr.Row():
                        process_btn = gr.Button("Generate Conversation Script", variant="primary", size="sm")
                        summary_btn = gr.Button("Generate Summary Report", variant="secondary", size="sm")
                    
                    download_btn = gr.Button("Download Report", variant="outline", size="sm", visible=False)
                
                with gr.Column(scale=2):
                    gr.Markdown("### Audio Player")
                    audio_player = gr.Audio(
                        label="Selected Audio File",
                        interactive=False,
                        show_label=False
                    )
                    
                    with gr.Tabs():
                        with gr.Tab("Conversation Script"):
                            conversation_output = gr.Textbox(
                                label="Generated Conversation",
                                lines=15,
                                max_lines=25,
                                interactive=False,
                                show_copy_button=True,
                                placeholder="Conversation script will appear here after processing..."
                            )
                        
                        with gr.Tab("Summary Report"):
                            summary_output = gr.Textbox(
                                label="Conversation Summary",
                                lines=15,
                                max_lines=25,
                                interactive=False,
                                show_copy_button=True,
                                placeholder="Summary report will appear here after processing..."
                            )
                    
                    # Hidden file component for download
                    summary_file = gr.File(label="Download Report", visible=False)
    
    # Event handlers
    list_btn.click(
        fn=list_s3_files,
        inputs=[access_key, bucket_name, ssl_enabled],
        outputs=[file_dropdown, gr.Textbox(visible=False)]
    )
    
    file_dropdown.change(
        fn=download_s3_file_for_player,
        inputs=[access_key, bucket_name, ssl_enabled, file_dropdown],
        outputs=audio_player
    )
    
    manual_upload.change(
        fn=handle_manual_upload,
        inputs=manual_upload,
        outputs=audio_player
    )
    
    process_btn.click(
        fn=generate_conversation_script,
        inputs=[whisper_url, whisper_token, pyannote_url, pyannote_token, language_main],
        outputs=conversation_output
    )
    
    def handle_summary_generation(conversation_text, bielik_url, bielik_token):
        summary = generate_summary_report(conversation_text, bielik_url, bielik_token)
        # Show download button if summary was generated successfully
        show_download = not summary.startswith("No conversation") and not summary.startswith("Please configure") and not summary.startswith("Error")
        return summary, gr.update(visible=show_download)
    
    summary_btn.click(
        fn=handle_summary_generation,
        inputs=[conversation_output, bielik_url, bielik_token],
        outputs=[summary_output, download_btn]
    )
    
    download_btn.click(
        fn=download_report,
        inputs=[summary_output, conversation_output],
        outputs=summary_file
    ).then(
        fn=lambda file: gr.update(visible=True) if file else gr.update(visible=False),
        inputs=summary_file,
        outputs=summary_file
    )
    
    # Test connection handlers - all output to shared status box
    def update_shared_status(test_result, test_name):
        return f"{test_name}: {test_result}"
    
    test_whisper_btn.click(
        fn=lambda url, token: update_shared_status(test_whisper_endpoint(url, token), "Whisper"),
        inputs=[whisper_url, whisper_token],
        outputs=shared_status
    )
    
    test_pyannote_btn.click(
        fn=lambda url, token: update_shared_status(test_pyannote_endpoint(url, token), "Pyannote"),
        inputs=[pyannote_url, pyannote_token],
        outputs=shared_status
    )
    
    test_bielik_btn.click(
        fn=lambda url, token: update_shared_status(test_bielik_endpoint(url, token), "Bielik"),
        inputs=[bielik_url, bielik_token],
        outputs=shared_status
    )
    
    test_s3_btn.click(
        fn=lambda key, bucket, ssl: update_shared_status(test_s3_connection(key, bucket, ssl), "S3"),
        inputs=[access_key, bucket_name, ssl_enabled],
        outputs=shared_status
    )

if __name__ == "__main__":
    demo.launch(server_name="0.0.0.0", server_port=7860, share=True)