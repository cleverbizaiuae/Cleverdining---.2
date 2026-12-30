"""AI photos for recipes and materials, using OpenAI's image API."""
import logging

import requests
from django.conf import settings
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)
ENDPOINT = 'https://api.openai.com/v1/images/generations'
TYPES = {'recipe': 'a menu photograph of the finished dish', 'material': 'a product photograph of one raw restaurant ingredient,'}
STYLES = {
    'recipe': 'Show one realistic serving of restaurant food or drink, professionally plated, in soft natural light on a '
              'restrained neutral background.',
    'material': 'Centred on a plain light warm-white background with soft even studio lighting and accurate natural colour. '
                'One subject only, no packaging.',
}


class PhotoUnavailable(APIException):
    status_code = 503
    default_detail = 'AI photos are not connected yet. Upload a photo instead.'


class PhotoFailed(APIException):
    status_code = 502
    default_detail = 'The photo could not be made. Try again or upload a photo.'


def image_ready():
    return bool(settings.OPENAI_API_KEY)


def generate_photo(kind, name, detail=''):
    """Return a square photo as a data URL."""
    if not image_ready():
        raise PhotoUnavailable()
    prompt = f'Create {TYPES[kind]} {name}. {detail} {STYLES[kind]} No text, no labels, no logo, no watermark, no people.'
    try:
        response = requests.post(ENDPOINT, timeout=(5, 55), headers={'Authorization': f'Bearer {settings.OPENAI_API_KEY}'}, json={
            'model': settings.OPENAI_IMAGE_MODEL, 'prompt': prompt, 'size': '1024x1024', 'quality': 'medium',
            'output_format': 'webp', 'output_compression': 80, 'n': 1,
        })
        response.raise_for_status()
        encoded = response.json()['data'][0]['b64_json']
    except requests.Timeout as failure:
        raise PhotoFailed('The photo took too long. Try again or upload a photo.') from failure
    except requests.HTTPError as failure:
        # The provider explains a refused key, model or quota. Keep that in our log, not on the screen.
        logger.error('Image provider refused a request: %s %s', failure.response.status_code, failure.response.text[:500])
        raise PhotoFailed() from failure
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as failure:
        logger.exception('Image provider returned no photo')
        raise PhotoFailed() from failure
    if not encoded:
        raise PhotoFailed()
    return f'data:image/webp;base64,{encoded}'
