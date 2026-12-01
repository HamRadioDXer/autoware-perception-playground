#!/usr/bin/env python3
"""Generate the recorder allowlist from the same deployment catalogue as the API."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.config import get_settings
from app.services.capture_selection import catalogue
from app.services.selected_capture import atomic

settings=get_settings()
sources=catalogue(settings)['sources']
atomic(settings.bag_job_root/'selected-capture-parameters.json', {
    'teaching_selected_capture':{'ros__parameters':{
        'allowed_topics':[s['topic'] for s in sources],
        'allowed_types':[s['msg_type'] for s in sources],
    }}
})
