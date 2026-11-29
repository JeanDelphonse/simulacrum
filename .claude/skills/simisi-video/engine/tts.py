"""Generate the voiceover lines with ElevenLabs (with character timestamps).

Writes .ds_tmp/video/vo/<id>.mp3 and <id>.json (alignment + spoken text).
Skips lines already generated. The API key is read from simulacrum/.env and
never printed.
"""
import base64
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
OUT = os.path.join(HERE, 'vo')
os.makedirs(OUT, exist_ok=True)


def key():
    for line in open(os.path.join(ROOT, '.env'), encoding='utf-8'):
        if line.startswith('ELEVENLABS_API_KEY='):
            return line.split('=', 1)[1].strip().strip('"\'')
    sys.exit('ELEVENLABS_API_KEY missing')


def spoken(text, say):
    # longest first so "simisi.io" is replaced before "SimiSI"
    for k in sorted(say, key=len, reverse=True):
        text = text.replace(k, say[k])
    return text


def main(which):
    cfg = json.load(open(os.path.join(HERE, 'narration.json'), encoding='utf-8'))
    lines = cfg[which]
    k = key()
    for i, ln in enumerate(lines):
        mp3 = os.path.join(OUT, ln['id'] + '.mp3')
        if os.path.exists(mp3):
            continue
        body = {
            'text': spoken(ln['text'], cfg['say']),
            'model_id': cfg['model_id'],
            'voice_settings': {'stability': 0.5, 'similarity_boost': 0.75, 'style': 0.15, 'use_speaker_boost': True},
            'previous_text': spoken(lines[i - 1]['text'], cfg['say']) if i else None,
            'next_text': spoken(lines[i + 1]['text'], cfg['say']) if i + 1 < len(lines) else None,
        }
        req = urllib.request.Request(
            'https://api.elevenlabs.io/v1/text-to-speech/%s/with-timestamps?output_format=mp3_44100_128'
            % cfg['voice_id'], data=json.dumps(body).encode('utf-8'),
            headers={'xi-api-key': k, 'Content-Type': 'application/json'})
        for attempt in range(3):
            try:
                data = json.load(urllib.request.urlopen(req, timeout=120))
                break
            except Exception as exc:
                print('retry', ln['id'], str(exc)[:120])
                time.sleep(3 + attempt * 5)
        else:
            sys.exit('failed ' + ln['id'])
        open(mp3, 'wb').write(base64.b64decode(data['audio_base64']))
        json.dump({'text': ln['text'], 'spoken': body['text'], 'alignment': data.get('alignment')},
                  open(os.path.join(OUT, ln['id'] + '.json'), 'w', encoding='utf-8'))
        print('ok', ln['id'])
        time.sleep(0.4)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'full')
