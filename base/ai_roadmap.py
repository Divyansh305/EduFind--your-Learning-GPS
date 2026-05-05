import json
import re
from urllib import error, parse, request

from django.conf import settings

from .models import Follow, Room, User


class RoadmapGenerationError(Exception):
    pass


class LocalProviderError(Exception):
    pass


ROADMAP_SCHEMA = {
    'type': 'object',
    'properties': {
        'headline': {'type': 'string'},
        'roadmap_summary': {'type': 'string'},
        'skill_keywords': {
            'type': 'array',
            'items': {'type': 'string'},
        },
        'people_search_terms': {
            'type': 'array',
            'items': {'type': 'string'},
        },
        'mentor_signals': {
            'type': 'array',
            'items': {'type': 'string'},
        },
        'starter_projects': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'title': {'type': 'string'},
                    'description': {'type': 'string'},
                    'stack_hint': {'type': 'string'},
                },
                'required': ['title', 'description', 'stack_hint'],
                'additionalProperties': False,
            },
        },
        'roadmap_steps': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'phase': {'type': 'string'},
                    'title': {'type': 'string'},
                    'focus': {'type': 'string'},
                    'deliverable': {'type': 'string'},
                    'actions': {
                        'type': 'array',
                        'items': {'type': 'string'},
                    },
                },
                'required': ['phase', 'title', 'focus', 'deliverable', 'actions'],
                'additionalProperties': False,
            },
        },
    },
    'required': [
        'headline',
        'roadmap_summary',
        'skill_keywords',
        'people_search_terms',
        'mentor_signals',
        'starter_projects',
        'roadmap_steps',
    ],
    'additionalProperties': False,
}

ROADMAP_SYSTEM_PROMPT = (
    'You are EduFind Roadmap Copilot, an AI mentor for college students. '
    'Generate practical, grounded learning roadmaps using only the provided context. '
    'Do not invent people from the platform. Focus on step-by-step growth, '
    'campus collaboration, and portfolio-worthy progress.'
)

ROADMAP_PROMPT_TEMPLATE = """
Create a personalized roadmap for this EduFind user.

User Profile and Activity Context:
{context}

Rules:
- Keep it practical for a college student.
- Include beginner-friendly projects.
- Keep phases and actions clear.
- Use the context to personalize the plan.
- Return only a valid JSON object.

JSON shape:
{{
  "headline": "",
  "roadmap_summary": "",
  "skill_keywords": [],
  "people_search_terms": [],
  "mentor_signals": [],
  "starter_projects": [
    {{
      "title": "",
      "description": "",
      "stack_hint": ""
    }}
  ],
  "roadmap_steps": [
    {{
      "phase": "",
      "title": "",
      "focus": "",
      "deliverable": "",
      "actions": []
    }}
  ]
}}
""".strip()


def _read_local_env_value(key):
    env_path = settings.BASE_DIR / '.env'
    if not env_path.exists():
        return ''

    for raw_line in env_path.read_text(encoding='utf-8-sig').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue

        env_key, value = line.split('=', 1)
        if env_key.strip() == key:
            return value.strip().strip('"').strip("'")
    return ''


def get_gemini_api_key():
    return (getattr(settings, 'GEMINI_API_KEY', '') or _read_local_env_value('GEMINI_API_KEY')).strip()


def get_gemini_model():
    return (getattr(settings, 'GEMINI_MODEL', '') or _read_local_env_value('GEMINI_MODEL') or 'gemini-1.5-flash').strip()


def get_ai_provider():
    return (
        getattr(settings, 'AI_PROVIDER', '')
        or _read_local_env_value('AI_PROVIDER')
        or 'ollama'
    ).strip().lower()


def get_ollama_base_url():
    return (
        getattr(settings, 'OLLAMA_BASE_URL', '')
        or _read_local_env_value('OLLAMA_BASE_URL')
        or 'http://localhost:11434'
    ).strip().rstrip('/')


def get_ollama_model():
    return (
        getattr(settings, 'OLLAMA_MODEL', '')
        or _read_local_env_value('OLLAMA_MODEL')
        or 'llama3:latest'
    ).strip()


def get_ollama_timeout():
    raw_timeout = (
        getattr(settings, 'OLLAMA_TIMEOUT', '')
        or _read_local_env_value('OLLAMA_TIMEOUT')
        or 180
    )
    try:
        return max(30, int(raw_timeout))
    except (TypeError, ValueError):
        return 180


def get_ai_provider_status():
    provider = get_ai_provider()
    if provider == 'ollama':
        return {
            'provider': 'ollama',
            'label': 'Ollama',
            'ready': bool(get_ollama_model()),
            'model': get_ollama_model(),
        }
    if provider == 'gemini':
        return {
            'provider': 'gemini',
            'label': 'Gemini',
            'ready': bool(get_gemini_api_key()),
            'model': get_gemini_model(),
        }
    return {
        'provider': 'local-fallback',
        'label': 'Local draft',
        'ready': True,
        'model': 'local-fallback',
    }


def generate_roadmap_for_user(user, cleaned_data):
    context_snapshot = build_context_snapshot(user, cleaned_data)
    ai_provider = get_ai_provider()

    try:
        if ai_provider == 'ollama':
            model_name = get_ollama_model()
            roadmap = _ollama_roadmap(cleaned_data, context_snapshot, model_name)
            provider = 'ollama'
            error_message = ''
        elif ai_provider == 'gemini' and get_gemini_api_key():
            gemini_api_key = get_gemini_api_key()
            gemini_model = get_gemini_model()
            roadmap = _gemini_roadmap(cleaned_data, context_snapshot, gemini_api_key, gemini_model)
            provider = 'gemini'
            model_name = gemini_model
            error_message = ''
        else:
            roadmap = _local_roadmap(cleaned_data, context_snapshot)
            provider = 'local-fallback'
            model_name = 'local-fallback'
            error_message = 'No AI provider is configured, so a local draft roadmap was generated.'
    except error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='ignore')
        detail = re.sub(r'AIza[0-9A-Za-z_-]+', '[redacted-api-key]', detail)
        raise RoadmapGenerationError(
            f'{ai_provider.title()} request failed. Please check the model/provider settings. {detail[:260]}'
        ) from exc
    except error.URLError:
        roadmap = _local_roadmap(cleaned_data, context_snapshot)
        provider = 'local-fallback'
        model_name = 'local-fallback'
        error_message = f'{ai_provider.title()} could not be reached, so a local draft roadmap was generated.'
    except (TimeoutError, LocalProviderError, OSError) as exc:
        roadmap = _local_roadmap(cleaned_data, context_snapshot)
        provider = 'local-fallback'
        model_name = 'local-fallback'
        error_message = (
            f'{ai_provider.title()} could not finish the request, so a local draft roadmap was generated. '
            f'{_short_error(exc)}'
        ).strip()
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        if ai_provider == 'ollama':
            roadmap = _local_roadmap(cleaned_data, context_snapshot)
            provider = 'local-fallback'
            model_name = 'local-fallback'
            error_message = (
                'Ollama returned a response EduFind could not parse, so a local draft roadmap was generated. '
                f'{_short_error(exc)}'
            ).strip()
        else:
            raise RoadmapGenerationError(
                f'{ai_provider.title()} returned an unexpected roadmap format. Please try again.'
            ) from exc
    except Exception as exc:
        if ai_provider == 'ollama':
            roadmap = _local_roadmap(cleaned_data, context_snapshot)
            provider = 'local-fallback'
            model_name = 'local-fallback'
            error_message = (
                'Ollama failed locally, so a local draft roadmap was generated. '
                f'{_short_error(exc)}'
            ).strip()
        else:
            raise

    keywords = _normalized_keywords(
        roadmap.get('skill_keywords', []) + roadmap.get('people_search_terms', []),
        cleaned_data.get('goal', ''),
        cleaned_data.get('target_role', ''),
    )
    recommended_people = recommend_people(user, keywords)

    return {
        'context_snapshot': context_snapshot,
        'roadmap': roadmap,
        'recommended_people': recommended_people,
        'provider': provider,
        'model_name': model_name,
        'error_message': error_message,
    }


def _short_error(exc):
    detail = str(exc).strip()
    if not detail:
        return ''
    return detail[:160]


def build_context_snapshot(user, cleaned_data):
    context = {
        'goal': cleaned_data['goal'],
        'target_role': cleaned_data.get('target_role', '').strip(),
        'experience_level': cleaned_data['experience_level'],
        'weekly_hours': cleaned_data['weekly_hours'],
        'consent': {
            'profile': bool(cleaned_data.get('include_profile_context')),
            'activity': bool(cleaned_data.get('include_activity_context')),
            'network': bool(cleaned_data.get('include_network_context')),
        },
    }

    if cleaned_data.get('include_profile_context'):
        context['profile'] = {
            'name': user.display_name,
            'headline': user.headline,
            'branch': user.branch,
            'year': user.year,
            'campus': user.campus,
            'skills': user.skills_list[:8],
            'bio': _truncate(user.bio or '', 280),
            'is_open_to_mentor': user.is_open_to_mentor,
        }

    if cleaned_data.get('include_activity_context'):
        joined_rooms = Room.objects.filter(participants=user).select_related('topic').order_by('-updated')[:4]
        projects = user.project_set.select_related('topic').order_by('-updated')[:4]
        posts = user.posts.select_related('topic').order_by('-created')[:4]
        context['activity'] = {
            'project_count': user.project_set.count(),
            'community_count': joined_rooms.count() + user.room_set.count(),
            'post_count': user.posts.count(),
            'hosted_communities': [
                {'name': room.name, 'topic': room.topic.name if room.topic else ''}
                for room in user.room_set.select_related('topic').order_by('-updated')[:3]
            ],
            'joined_communities': [
                {'name': room.name, 'topic': room.topic.name if room.topic else ''}
                for room in joined_rooms
            ],
            'projects': [
                {
                    'title': project.title,
                    'topic': project.topic.name if project.topic else '',
                    'stack': project.stack_list[:5],
                    'open_to_collaborators': project.looking_for_collaborators,
                }
                for project in projects
            ],
            'recent_posts': [
                {
                    'topic': post.topic.name if post.topic else '',
                    'hashtags': post.hashtags[:4],
                    'is_opportunity': post.is_opportunity,
                }
                for post in posts
            ],
        }

    if cleaned_data.get('include_network_context'):
        following = user.following_links.select_related('following').order_by('-created')[:5]
        context['network'] = {
            'following_count': user.following_count,
            'followers_count': user.follower_count,
            'following': [
                {
                    'name': link.following.display_name,
                    'headline': _truncate(link.following.headline, 120),
                    'skills': link.following.skills_list[:5],
                    'is_open_to_mentor': link.following.is_open_to_mentor,
                }
                for link in following
            ],
        }

    return context


def build_roadmap_prompt(context_snapshot):
    return ROADMAP_PROMPT_TEMPLATE.format(
        context=json.dumps(context_snapshot, indent=2)
    )


def recommend_people(current_user, keywords, limit=5):
    keywords = _normalized_keywords(keywords)
    candidates = _rank_candidate_users(current_user, keywords)
    ranked = []
    for score, developer, reasons in candidates[:limit]:
        ranked.append({
            'id': developer.id,
            'reasons': reasons[:3],
            'score': score,
        })
    return ranked


def _rank_candidate_users(current_user, keywords):
    followed_ids = set()
    if current_user.is_authenticated:
        followed_ids = set(
            Follow.objects.filter(follower=current_user).values_list('following_id', flat=True)
        )

    developers = list(
        User.objects.exclude(id=current_user.id).prefetch_related('project_set', 'room_set')
    )

    ranked = []
    for developer in developers:
        score = 0
        reasons = []
        text = ' '.join(
            filter(
                None,
                [
                    developer.headline,
                    developer.bio,
                    developer.skills,
                    developer.branch,
                    developer.campus,
                ],
            )
        ).lower()
        developer_skills = [skill.lower() for skill in developer.skills_list]

        for keyword in keywords:
            if keyword in developer_skills:
                score += 8
                reasons.append(f'Matches {keyword}')
            elif keyword in text:
                score += 4
                reasons.append(f'Relevant to {keyword}')

        project_count = developer.project_set.count()
        community_count = developer.room_set.count()
        if developer.is_open_to_mentor:
            score += 6
            reasons.append('Open to mentor')
        if project_count:
            score += min(project_count, 3)
            reasons.append(f'{project_count} visible project{"s" if project_count != 1 else ""}')
        if community_count:
            score += 1
            reasons.append('Active in communities')
        if developer.id in followed_ids:
            score -= 1

        if score > 0:
            ranked.append((score, developer, _dedupe(reasons)))

    ranked.sort(
        key=lambda item: (
            -item[0],
            not item[1].is_open_to_mentor,
            -item[1].project_set.count(),
            item[1].username.lower(),
        )
    )

    if ranked:
        return ranked

    fallback = []
    for developer in developers:
        project_count = developer.project_set.count()
        base_score = (4 if developer.is_open_to_mentor else 0) + min(project_count, 3)
        if base_score:
            reasons = []
            if developer.is_open_to_mentor:
                reasons.append('Open to mentor')
            if project_count:
                reasons.append(f'{project_count} visible project{"s" if project_count != 1 else ""}')
            fallback.append((base_score, developer, reasons))
    fallback.sort(key=lambda item: (-item[0], item[1].username.lower()))
    return fallback


def _gemini_roadmap(cleaned_data, context_snapshot, api_key, model_name):
    endpoint = (
        f'https://generativelanguage.googleapis.com/v1beta/models/'
        f'{parse.quote(model_name)}:generateContent'
    )
    payload = {
        'system_instruction': {
            'parts': [{
                'text': ROADMAP_SYSTEM_PROMPT
            }]
        },
        'contents': [{
            'parts': [{
                'text': build_roadmap_prompt(context_snapshot)
            }]
        }],
        'generationConfig': {
            'temperature': 0.45,
            'responseMimeType': 'application/json',
        },
    }

    body = json.dumps(payload).encode('utf-8')
    req = request.Request(
        endpoint,
        data=body,
        headers={
            'Content-Type': 'application/json',
            'X-goog-api-key': api_key,
        },
        method='POST',
    )
    with request.urlopen(req, timeout=30) as response:
        raw = json.loads(response.read().decode('utf-8'))

    response_text = raw['candidates'][0]['content']['parts'][0]['text']
    return _parse_and_normalize_roadmap(response_text, cleaned_data)


def _ollama_roadmap(cleaned_data, context_snapshot, model_name):
    endpoint = f'{get_ollama_base_url()}/api/generate'
    payload = {
        'model': model_name,
        'system': ROADMAP_SYSTEM_PROMPT,
        'prompt': build_roadmap_prompt(context_snapshot),
        'stream': False,
        'format': 'json',
        'options': {
            'temperature': 0.45,
            'num_predict': 900,
        },
    }
    body = json.dumps(payload).encode('utf-8')
    req = request.Request(
        endpoint,
        data=body,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    with request.urlopen(req, timeout=get_ollama_timeout()) as response:
        raw = json.loads(response.read().decode('utf-8'))

    response_text = raw.get('response', '')
    if not response_text:
        raise LocalProviderError('Ollama returned an empty response.')
    return _parse_and_normalize_roadmap(response_text, cleaned_data)


def clean_response(text):
    return (
        str(text)
        .strip()
        .replace('```json', '')
        .replace('```JSON', '')
        .replace('```', '')
        .strip()
    )


def _parse_json_response(text):
    cleaned = clean_response(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find('{')
        end = cleaned.rfind('}')
        if start == -1 or end == -1 or end <= start:
            raise
        return json.loads(cleaned[start:end + 1])


def _parse_and_normalize_roadmap(response_text, cleaned_data):
    roadmap = _parse_json_response(response_text)
    roadmap = _normalize_roadmap_payload(roadmap, cleaned_data)
    roadmap['skill_keywords'] = _normalized_keywords(roadmap.get('skill_keywords', []))
    roadmap['people_search_terms'] = _normalized_keywords(roadmap.get('people_search_terms', []))
    roadmap['mentor_signals'] = _clean_string_list(roadmap.get('mentor_signals', []))
    return roadmap


def _local_roadmap(cleaned_data, context_snapshot):
    goal = cleaned_data['goal']
    role = cleaned_data.get('target_role', '').strip() or 'campus-ready developer'
    weekly_hours = cleaned_data['weekly_hours']
    level = cleaned_data['experience_level']
    detected_keywords = _normalized_keywords([], goal, role)
    primary_keyword = detected_keywords[0] if detected_keywords else 'python'

    return {
        'headline': f'A practical roadmap for {goal[:60]}',
        'roadmap_summary': (
            f'This local draft roadmap is tuned for a {level} learner who can invest about '
            f'{weekly_hours} hours each week. It focuses on building momentum, small deliverables, '
            f'and visible campus-facing work.'
        ),
        'skill_keywords': detected_keywords[:6] or ['python', 'problem solving', 'git'],
        'people_search_terms': [
            primary_keyword,
            role.lower(),
            'mentor',
            'project',
        ],
        'mentor_signals': [
            'People with public projects in the same stack',
            'Mentors who are open to guide juniors',
            'Builders active in the communities you want to join',
        ],
        'starter_projects': [
            {
                'title': f'{primary_keyword.title()} Notes and Practice Tracker',
                'description': 'A small but complete app to practice fundamentals and share progress.',
                'stack_hint': f'{primary_keyword.title()}, Git, simple deployment',
            },
            {
                'title': 'Campus Resource Finder',
                'description': 'A practical student-facing project that grows from CRUD to search and recommendations.',
                'stack_hint': 'Django or Flask, SQLite, frontend basics',
            },
        ],
        'roadmap_steps': [
            {
                'phase': 'Weeks 1-2',
                'title': 'Build the foundation',
                'focus': f'Understand the basics of {primary_keyword} and create a daily practice rhythm.',
                'deliverable': 'A visible study log and a small repo with beginner exercises.',
                'actions': [
                    f'Study the core syntax and problem-solving patterns for {primary_keyword}.',
                    'Write short notes after each study session.',
                    'Share one small update on EduFind each week.',
                ],
            },
            {
                'phase': 'Weeks 3-4',
                'title': 'Turn learning into mini-projects',
                'focus': 'Apply the basics in small, complete tasks.',
                'deliverable': 'Two mini projects with README files and screenshots.',
                'actions': [
                    'Build one tiny solo project and one utility script.',
                    'Ask for feedback from a mentor or builder on EduFind.',
                    'Improve naming, structure, and Git habits.',
                ],
            },
            {
                'phase': 'Weeks 5-6',
                'title': 'Join the ecosystem',
                'focus': 'Connect your learning with real campus people and work.',
                'deliverable': 'A project contribution, community post, or collaboration request.',
                'actions': [
                    'Follow builders working in your target stack.',
                    'Join at least one relevant community and ask a useful question.',
                    'Try contributing to a visible campus project.',
                ],
            },
            {
                'phase': 'Weeks 7-8',
                'title': 'Create portfolio momentum',
                'focus': 'Package your learning into a stronger, resume-worthy outcome.',
                'deliverable': 'One polished project page and a roadmap for the next skill jump.',
                'actions': [
                    'Refactor your best project and add documentation.',
                    'Write a post summarizing what you learned.',
                    'Decide the next specialization based on feedback and project interest.',
                ],
            },
        ],
    }


def _normalized_keywords(*chunks):
    keywords = []
    for chunk in chunks:
        if isinstance(chunk, list):
            values = chunk
        else:
            values = re.findall(r'[A-Za-z][A-Za-z0-9+#.-]{1,20}', str(chunk))
        for value in values:
            cleaned = str(value).strip().lower()
            if cleaned and cleaned not in keywords and cleaned not in {'with', 'from', 'that', 'this', 'want', 'your', 'into', 'about', 'starting'}:
                keywords.append(cleaned)
    return keywords[:12]


def _clean_string_list(values):
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        values = list(values) if isinstance(values, tuple) else []
    cleaned = []
    for value in values:
        text = str(value).strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def _normalize_roadmap_payload(roadmap, cleaned_data):
    if not isinstance(roadmap, dict):
        return _local_roadmap(cleaned_data, {'goal': cleaned_data['goal']})

    fallback = _local_roadmap(cleaned_data, {'goal': cleaned_data['goal']})
    normalized = fallback.copy()
    normalized.update({
        key: roadmap.get(key, fallback[key])
        for key in [
            'headline',
            'roadmap_summary',
            'skill_keywords',
            'people_search_terms',
            'mentor_signals',
            'starter_projects',
            'roadmap_steps',
        ]
    })

    starter_projects = normalized.get('starter_projects', [])
    if not isinstance(starter_projects, list):
        starter_projects = []
    normalized['starter_projects'] = [
        {
            'title': str(item.get('title', 'Starter project')).strip(),
            'description': str(item.get('description', 'Build a small portfolio-ready project.')).strip(),
            'stack_hint': str(item.get('stack_hint', 'Git, documentation, deployment')).strip(),
        }
        for item in starter_projects
        if isinstance(item, dict)
    ] or fallback['starter_projects']

    roadmap_steps = normalized.get('roadmap_steps', [])
    if not isinstance(roadmap_steps, list):
        roadmap_steps = []
    normalized['roadmap_steps'] = [
        {
            'phase': str(item.get('phase', 'Next step')).strip(),
            'title': str(item.get('title', 'Build momentum')).strip(),
            'focus': str(item.get('focus', 'Practice consistently and ship small work.')).strip(),
            'deliverable': str(item.get('deliverable', 'A visible learning artifact.')).strip(),
            'actions': _clean_string_list(item.get('actions', [])) or ['Practice, document progress, and ask for feedback.'],
        }
        for item in roadmap_steps
        if isinstance(item, dict)
    ] or fallback['roadmap_steps']

    return normalized


def _dedupe(values):
    seen = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


def _truncate(value, limit):
    value = value or ''
    if len(value) <= limit:
        return value
    return f'{value[:limit - 3]}...'
