from collections import Counter
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .forms import (
    ChannelForm,
    MyUserCreationForm,
    PostCommentForm,
    PostForm,
    RoadmapRequestForm,
    ProjectForm,
    ProjectRequestForm,
    RoomForm,
    RoomResourceForm,
    UserForm,
)
from .ai_roadmap import RoadmapGenerationError, generate_roadmap_for_user, get_ai_provider_status
from .models import (
    Channel,
    Follow,
    Message,
    Notification,
    Post,
    PostComment,
    PostLike,
    Project,
    ProjectRequest,
    RoadmapSession,
    Room,
    RoomResource,
    Topic,
    User,
)


def _get_query(request):
    return request.GET.get('q', '').strip()


def _safe_next_url(request):
    next_url = request.GET.get('next') or request.POST.get('next') or ''
    if url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return ''


def _login_url_with_next(next_url):
    if not next_url:
        return reverse('login')
    return f"{reverse('login')}?{urlencode({'next': next_url})}"


def _topic_list(limit=6):
    topics = list(Topic.objects.prefetch_related('room_set').order_by('name'))
    for topic in topics:
        topic.room_total = len(topic.room_set.all())
    topics.sort(key=lambda topic: (-topic.room_total, topic.name.lower()))
    return topics[:limit]


def _developer_queryset(q):
    return User.objects.filter(
        Q(name__icontains=q) |
        Q(username__icontains=q) |
        Q(headline__icontains=q) |
        Q(skills__icontains=q) |
        Q(branch__icontains=q) |
        Q(campus__icontains=q) |
        Q(bio__icontains=q)
    ).prefetch_related('project_set', 'room_set').order_by('username')


def _decorate_developers(developers, current_user=None):
    developers = list(developers)
    developer_ids = [developer.id for developer in developers]
    following_ids = set()

    if current_user and current_user.is_authenticated and developer_ids:
        following_ids = set(
            Follow.objects.filter(
                follower=current_user,
                following_id__in=developer_ids,
            ).values_list('following_id', flat=True)
        )

    for developer in developers:
        developer.project_count = len(developer.project_set.all())
        developer.hosted_room_count = len(developer.room_set.all())
        developer.is_followed = developer.id in following_ids

    developers.sort(key=lambda developer: (
        not developer.is_open_to_mentor,
        -developer.project_count,
        developer.username.lower(),
    ))
    return developers


def _resolve_topic(topic_name):
    clean_name = topic_name.strip()
    if not clean_name:
        return None

    topic = Topic.objects.filter(name__iexact=clean_name).first()
    if topic:
        return topic

    return Topic.objects.create(name=clean_name)


def _default_channel_definitions():
    return [
        ('general', Channel.GENERAL, 'Main discussion for the community.'),
        ('announcements', Channel.ANNOUNCEMENTS, 'Important updates from the host or leads.'),
        ('help-desk', Channel.HELP, 'Ask questions and unblock each other.'),
        ('resources', Channel.RESOURCES, 'Share roadmaps, docs, and useful links.'),
    ]


def _ensure_default_channels(room):
    existing_names = set(room.channels.values_list('name', flat=True))
    created_any = False
    for name, channel_type, description in _default_channel_definitions():
        if name not in existing_names:
            Channel.objects.create(
                room=room,
                name=name,
                channel_type=channel_type,
                description=description,
            )
            created_any = True
    if created_any and hasattr(room, '_prefetched_objects_cache'):
        room._prefetched_objects_cache.pop('channels', None)
    return room.channels.all()


def _channel_queryset(room):
    return room.channels.all().order_by('created', 'name')


def _selected_channel(room, channel_id=None):
    channels = list(_ensure_default_channels(room))
    if not channels:
        return None, []

    selected = next((channel for channel in channels if str(channel.id) == str(channel_id)), channels[0])
    return selected, channels


def _project_queryset(q=''):
    projects = Project.objects.select_related('owner', 'topic').prefetch_related('collaborators', 'collaboration_requests')
    if q:
        projects = projects.filter(
            Q(title__icontains=q) |
            Q(summary__icontains=q) |
            Q(stack__icontains=q) |
            Q(collaboration_needs__icontains=q) |
            Q(topic__name__icontains=q) |
            Q(owner__name__icontains=q) |
            Q(owner__username__icontains=q)
        ).distinct()
    return projects


def _decorate_projects(projects, current_user=None):
    projects = list(projects)
    current_user_id = current_user.id if current_user and current_user.is_authenticated else None

    for project in projects:
        collaborators = list(project.collaborators.all())
        requests = list(project.collaboration_requests.all())
        collaborator_ids = {collaborator.id for collaborator in collaborators}
        current_request = None
        if current_user_id:
            current_request = next(
                (item for item in requests if item.applicant_id == current_user_id),
                None,
            )

        project.collaborators_total = len(collaborators)
        project.pending_request_total = sum(
            1 for item in requests if item.status == ProjectRequest.PENDING
        )
        project.current_user_request = current_request
        project.has_pending_request = bool(
            current_request and current_request.status == ProjectRequest.PENDING
        )
        project.is_collaborator = bool(
            current_user_id and current_user_id in collaborator_ids
        )
        project.can_request = bool(
            current_user_id and
            current_user_id != project.owner_id and
            project.looking_for_collaborators and
            not project.is_collaborator and
            not project.has_pending_request
        )

    return projects


def _sort_project_requests(requests):
    status_order = {
        ProjectRequest.PENDING: 0,
        ProjectRequest.ACCEPTED: 1,
        ProjectRequest.DECLINED: 2,
    }
    requests = list(requests)
    requests.sort(key=lambda item: item.created, reverse=True)
    requests.sort(key=lambda item: status_order.get(item.status, 99))
    return requests


def _post_queryset(q=''):
    posts = Post.objects.select_related('author', 'topic').prefetch_related('likes', 'comments__user')
    if q:
        posts = posts.filter(
            Q(body__icontains=q) |
            Q(topic__name__icontains=q) |
            Q(author__name__icontains=q) |
            Q(author__username__icontains=q)
        )
    return posts


def _decorate_posts(posts, current_user=None):
    posts = list(posts)
    post_ids = [post.id for post in posts]
    liked_ids = set()

    if current_user and current_user.is_authenticated and post_ids:
        liked_ids = set(
            PostLike.objects.filter(
                user=current_user,
                post_id__in=post_ids,
            ).values_list('post_id', flat=True)
        )

    for post in posts:
        comments = list(post.comments.all())
        post.likes_total = len(post.likes.all())
        post.comments_total = len(comments)
        post.preview_comments = comments[:3]
        post.tag_list = [f'#{tag}' for tag in post.hashtags[:4]]
        post.is_liked = post.id in liked_ids

    return posts


def _trending_tags(posts, limit=5):
    tags = Counter()
    for post in posts:
        tags.update(post.hashtags)

    return [
        {'name': f'#{name}', 'count': count}
        for name, count in tags.most_common(limit)
    ]


def _hydrate_recommended_people(people_payload, current_user):
    people_payload = people_payload or []
    order = {
        item['id']: index
        for index, item in enumerate(people_payload)
        if item.get('id')
    }
    if not order:
        return []

    developers = _decorate_developers(
        User.objects.filter(id__in=order.keys()).prefetch_related('project_set', 'room_set'),
        current_user,
    )
    for developer in developers:
        details = people_payload[order[developer.id]]
        developer.recommendation_reasons = details.get('reasons', [])
        developer.recommendation_score = details.get('score', 0)

    developers.sort(key=lambda developer: order.get(developer.id, 999))
    return developers


def _create_notification(recipient, actor, notification_type, verb, post=None, comment=None):
    if not recipient or actor == recipient:
        return

    Notification.objects.create(
        recipient=recipient,
        actor=actor,
        notification_type=notification_type,
        verb=verb,
        post=post,
        comment=comment,
    )


def _auth_page_context(page='login', form=None, next_url=''):
    auth_metrics = [
        {'value': User.objects.count(), 'label': 'Developers'},
        {'value': Room.objects.count(), 'label': 'Communities'},
        {'value': Project.objects.count(), 'label': 'Projects'},
        {'value': User.objects.filter(is_open_to_mentor=True).count(), 'label': 'Mentors'},
    ]

    auth_rooms = Room.objects.select_related('topic', 'host').prefetch_related('participants').order_by('-updated')[:2]
    auth_projects = Project.objects.select_related('owner', 'topic').order_by('-looking_for_collaborators', '-updated')[:2]

    if page == 'login':
        auth_heading = 'Jump back into your campus builder network.'
        auth_copy = 'Track active communities, discover seniors, and keep collaboration moving without hunting through random group chats.'
        auth_cta = 'Login'
        auth_secondary_prompt = 'Need an account?'
        auth_secondary_url = reverse('register')
        auth_secondary_label = 'Create one'
    else:
        auth_heading = 'Build the developer profile you wish existed on day one.'
        auth_copy = 'Join a campus network where projects stay visible, communities stay searchable, and the next batch can actually build on what came before.'
        auth_cta = 'Create Account'
        auth_secondary_prompt = 'Already part of EduFind?'
        auth_secondary_url = reverse('login')
        auth_secondary_label = 'Login instead'

    if next_url:
        auth_secondary_url = f"{auth_secondary_url}?{urlencode({'next': next_url})}"

    return {
        'page': page,
        'form': form,
        'next_url': next_url,
        'auth_heading': auth_heading,
        'auth_copy': auth_copy,
        'auth_cta': auth_cta,
        'auth_secondary_prompt': auth_secondary_prompt,
        'auth_secondary_url': auth_secondary_url,
        'auth_secondary_label': auth_secondary_label,
        'auth_metrics': auth_metrics,
        'auth_rooms': auth_rooms,
        'auth_projects': auth_projects,
        'auth_highlights': [
            'Searchable developer profiles by stack, branch, and campus',
            'Community workspaces with channels and resources',
            'Project collaboration requests with approval workflow',
        ],
    }


def loginPage(request):
    page = 'login'
    if request.user.is_authenticated:
        return redirect('home')

    next_url = _safe_next_url(request)

    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        password = request.POST.get('password', '')
        user = User.objects.filter(email__iexact=email).first()

        if user is None:
            messages.error(request, 'No account was found for that email address.')
        else:
            authenticated_user = authenticate(
                request,
                username=user.username,
                password=password,
            )
            if authenticated_user is not None:
                login(request, authenticated_user)
                return redirect(next_url or 'home')
            messages.error(request, 'Email or password is incorrect.')

    return render(
        request,
        'base/login_register.html',
        _auth_page_context(page=page, next_url=next_url),
    )


def logoutUser(request):
    logout(request)
    messages.success(request, 'You have been logged out.')
    return redirect('home')


def registerPage(request):
    form = MyUserCreationForm(request.POST or None)
    next_url = _safe_next_url(request)

    if request.method == 'POST':
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, 'Your developer profile is ready. Start exploring.')
            return redirect(next_url or 'home')
        messages.error(request, 'Please fix the highlighted fields and try again.')

    return render(
        request,
        'base/login_register.html',
        _auth_page_context(page='register', form=form, next_url=next_url),
    )


def home(request):
    q = _get_query(request)
    selected_domain = request.GET.get('domain', '').strip()
    active_filter = selected_domain or q
    domain_mode = bool(selected_domain)
    search_mode = bool(q and not selected_domain)

    rooms = Room.objects.select_related('host', 'topic').prefetch_related('participants')
    if selected_domain:
        rooms = rooms.filter(topic__name__iexact=selected_domain)
    elif q:
        rooms = rooms.filter(
            Q(topic__name__icontains=q) |
            Q(name__icontains=q) |
            Q(description__icontains=q)
        ).distinct()

    developers = _developer_queryset(active_filter)
    if request.user.is_authenticated:
        developers = developers.exclude(id=request.user.id)
    developers = _decorate_developers(developers, request.user)[:6]

    featured_projects = _decorate_projects(
        _project_queryset(active_filter).order_by('-looking_for_collaborators', '-updated')[:4],
        request.user,
    )

    room_messages = Message.objects.select_related('user', 'room', 'room__topic')
    if selected_domain:
        room_messages = room_messages.filter(room__topic__name__iexact=selected_domain)
    elif q:
        room_messages = room_messages.filter(
            Q(room__topic__name__icontains=q) |
            Q(room__name__icontains=q) |
            Q(body__icontains=q)
        )
    room_messages = room_messages.order_by('-created')[:6]

    feed_posts = _decorate_posts(_post_queryset(active_filter)[:6], request.user)
    opportunity_posts = _decorate_posts(_post_queryset(active_filter).filter(is_opportunity=True)[:3], request.user)

    site_stats = [
        {'value': User.objects.count(), 'label': 'Developers'},
        {'value': Room.objects.count(), 'label': 'Communities'},
        {'value': Post.objects.count(), 'label': 'Feed posts'},
        {'value': User.objects.filter(is_open_to_mentor=True).count(), 'label': 'Mentors'},
    ]

    context = {
        'rooms': rooms,
        'topics': _topic_list(),
        'topic_count': Topic.objects.count(),
        'room_count': rooms.count(),
        'room_messages': room_messages,
        'developers': developers,
        'featured_projects': featured_projects,
        'site_stats': site_stats,
        'current_query': active_filter,
        'selected_domain': selected_domain,
        'domain_mode': domain_mode,
        'search_mode': search_mode,
        'searching': bool(active_filter),
        'search_result_counts': {
            'communities': rooms.count(),
            'posts': len(feed_posts),
            'developers': len(developers),
            'projects': len(featured_projects),
        },
        'post_form': PostForm(),
        'feed_posts': feed_posts,
        'trending_tags': _trending_tags(feed_posts),
        'opportunity_posts': opportunity_posts,
    }
    return render(request, 'base/home.html', context)


def room(request, pk):
    room = get_object_or_404(
        Room.objects.select_related('host', 'topic').prefetch_related('participants'),
        id=pk,
    )
    selected_channel, channels = _selected_channel(room, request.GET.get('channel'))
    room_messages = Message.objects.select_related('user', 'channel').filter(room=room)
    if selected_channel is not None:
        if selected_channel.channel_type == Channel.GENERAL:
            room_messages = room_messages.filter(Q(channel=selected_channel) | Q(channel__isnull=True))
        else:
            room_messages = room_messages.filter(channel=selected_channel)
    room_messages = room_messages.order_by('created')
    resources = room.resources.select_related('created_by', 'channel')
    if selected_channel is not None and selected_channel.channel_type != Channel.GENERAL:
        channel_resources = resources.filter(Q(channel=selected_channel) | Q(channel__isnull=True))
    else:
        channel_resources = resources
    participants = room.participants.all()

    if request.method == 'POST':
        if not request.user.is_authenticated:
            return redirect(_login_url_with_next(request.get_full_path()))

        body = request.POST.get('body', '').strip()
        if not body:
            messages.error(request, 'Write a message before posting.')
            redirect_url = reverse('room', kwargs={'pk': room.id})
            if selected_channel:
                redirect_url = f'{redirect_url}?channel={selected_channel.id}'
            return redirect(redirect_url)

        Message.objects.create(
            user=request.user,
            room=room,
            channel=selected_channel,
            body=body,
        )
        room.participants.add(request.user)
        redirect_url = reverse('room', kwargs={'pk': room.id})
        if selected_channel:
            redirect_url = f'{redirect_url}?channel={selected_channel.id}'
        return redirect(redirect_url)

    context = {
        'room': room,
        'room_messages': room_messages,
        'participants': participants,
        'message_count': room_messages.count(),
        'channels': channels,
        'selected_channel': selected_channel,
        'resources': channel_resources[:8],
        'resource_total': channel_resources.count(),
    }
    return render(request, 'base/room.html', context)


def userProfile(request, pk):
    user = get_object_or_404(User, id=pk)
    rooms = user.room_set.select_related('topic').prefetch_related('participants')
    room_messages = user.message_set.select_related('room').order_by('-created')
    projects = _decorate_projects(
        user.project_set.select_related('topic', 'owner').prefetch_related('collaborators', 'collaboration_requests').order_by('-updated'),
        request.user,
    )
    user_posts = _decorate_posts(_post_queryset().filter(author=user)[:6], request.user)

    can_follow = request.user.is_authenticated and request.user != user
    is_following = False
    if can_follow:
        is_following = Follow.objects.filter(follower=request.user, following=user).exists()

    profile_stats = [
        {'value': len(user_posts), 'label': 'Posts'},
        {'value': len(projects), 'label': 'Projects'},
        {'value': user.follower_count, 'label': 'Followers'},
        {'value': user.following_count, 'label': 'Following'},
    ]

    context = {
        'user': user,
        'rooms': rooms,
        'room_messages': room_messages[:4],
        'topics': _topic_list(),
        'topic_count': Topic.objects.count(),
        'projects': projects,
        'profile_stats': profile_stats,
        'user_posts': user_posts,
        'can_follow': can_follow,
        'is_following': is_following,
    }
    return render(request, 'base/profile.html', context)


@login_required(login_url='login')
def createRoom(request):
    form = RoomForm(request.POST or None)
    topics = _topic_list(limit=12)

    if request.method == 'POST':
        topic = _resolve_topic(request.POST.get('topic', ''))
        if topic is None:
            messages.error(request, 'Choose or create a domain for the community.')
        elif form.is_valid():
            room = form.save(commit=False)
            room.host = request.user
            room.topic = topic
            room.save()
            _ensure_default_channels(room)
            messages.success(request, 'Community created successfully.')
            return redirect('room', pk=room.id)
        else:
            messages.error(request, 'Please review the form and try again.')

    context = {
        'form': form,
        'topics': topics,
        'back_url': request.META.get('HTTP_REFERER') or reverse('home'),
    }
    return render(request, 'base/room_form.html', context)


@login_required(login_url='login')
def createProject(request):
    form = ProjectForm(request.POST or None)
    if request.method == 'POST':
        if form.is_valid():
            project = form.save(commit=False)
            project.owner = request.user
            project.save()
            messages.success(request, 'Project added to your campus profile.')
            return redirect('project-detail', pk=project.id)
        messages.error(request, 'Please review the project details and try again.')

    return render(request, 'base/project_form.html', {
        'form': form,
        'form_title': 'Add a project to your profile',
        'submit_label': 'Save Project',
        'back_url': reverse('user-profile', kwargs={'pk': request.user.id}),
    })


def projectDetail(request, pk):
    project = get_object_or_404(
        Project.objects.select_related('owner', 'topic').prefetch_related('collaborators', 'collaboration_requests__applicant'),
        id=pk,
    )
    project = _decorate_projects([project], request.user)[0]
    collaboration_requests = _sort_project_requests(
        ProjectRequest.objects.select_related('applicant').filter(project=project)
    )

    context = {
        'project': project,
        'collaborators': project.collaborators.all(),
        'collaboration_requests': collaboration_requests,
        'request_form': ProjectRequestForm(),
    }
    return render(request, 'base/project_detail.html', context)


@login_required(login_url='login')
def updateProject(request, pk):
    project = get_object_or_404(Project, id=pk)
    if request.user != project.owner:
        return HttpResponse('You are not allowed here.', status=403)

    form = ProjectForm(request.POST or None, instance=project)
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            messages.success(request, 'Project updated successfully.')
            return redirect('project-detail', pk=project.id)
        messages.error(request, 'Please review the project details and try again.')

    return render(request, 'base/project_form.html', {
        'form': form,
        'project': project,
        'form_title': 'Update project workspace',
        'submit_label': 'Update Project',
        'back_url': reverse('project-detail', kwargs={'pk': project.id}),
    })


@login_required(login_url='login')
def deleteProject(request, pk):
    project = get_object_or_404(Project, id=pk)

    if request.user != project.owner:
        return HttpResponse('You are not allowed here.', status=403)

    if request.method == 'POST':
        project.delete()
        messages.success(request, 'Project deleted.')
        return redirect('user-profile', pk=request.user.id)

    return render(request, 'base/delete.html', {
        'obj': project,
        'back_url': reverse('project-detail', kwargs={'pk': project.id}),
    })


@login_required(login_url='login')
def requestProjectCollaboration(request, pk):
    project = get_object_or_404(Project.objects.select_related('owner').prefetch_related('collaborators'), id=pk)

    if request.method != 'POST':
        return redirect('project-detail', pk=project.id)

    if request.user == project.owner:
        messages.error(request, 'You already own this project.')
        return redirect('project-detail', pk=project.id)

    if project.collaborators.filter(id=request.user.id).exists():
        messages.error(request, 'You are already a collaborator on this project.')
        return redirect('project-detail', pk=project.id)

    if not project.looking_for_collaborators:
        messages.error(request, 'This project is not currently open to collaborators.')
        return redirect('project-detail', pk=project.id)

    form = ProjectRequestForm(request.POST)
    if form.is_valid():
        collaboration_request, created = ProjectRequest.objects.get_or_create(
            project=project,
            applicant=request.user,
            defaults={
                'message': form.cleaned_data['message'],
                'status': ProjectRequest.PENDING,
            },
        )
        if not created and collaboration_request.status == ProjectRequest.PENDING:
            messages.error(request, 'You already have a pending request for this project.')
            return redirect('project-detail', pk=project.id)

        if not created:
            collaboration_request.message = form.cleaned_data['message']
            collaboration_request.status = ProjectRequest.PENDING
            collaboration_request.save()

        _create_notification(
            recipient=project.owner,
            actor=request.user,
            notification_type=Notification.PROJECT,
            verb=f'requested to collaborate on {project.title}',
            project=project,
        )
        messages.success(request, 'Your collaboration request has been sent.')
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)

    return redirect('project-detail', pk=project.id)


@login_required(login_url='login')
def manageProjectRequest(request, pk, request_id, action):
    project = get_object_or_404(Project, id=pk, owner=request.user)
    collaboration_request = get_object_or_404(
        ProjectRequest.objects.select_related('applicant', 'project'),
        id=request_id,
        project=project,
    )
    next_url = request.POST.get('next') or reverse('project-detail', kwargs={'pk': project.id})

    if request.method != 'POST':
        return redirect(next_url)

    if action == 'accept':
        collaboration_request.status = ProjectRequest.ACCEPTED
        collaboration_request.save()
        project.collaborators.add(collaboration_request.applicant)
        _create_notification(
            recipient=collaboration_request.applicant,
            actor=request.user,
            notification_type=Notification.PROJECT,
            verb=f'accepted your collaboration request for {project.title}',
            project=project,
        )
        messages.success(request, f'{collaboration_request.applicant.display_name} has been added as a collaborator.')
    elif action == 'decline':
        collaboration_request.status = ProjectRequest.DECLINED
        collaboration_request.save()
        _create_notification(
            recipient=collaboration_request.applicant,
            actor=request.user,
            notification_type=Notification.PROJECT,
            verb=f'declined your collaboration request for {project.title}',
            project=project,
        )
        messages.success(request, 'Collaboration request declined.')
    else:
        messages.error(request, 'Unknown action requested.')

    return redirect(next_url)


@login_required(login_url='login')
def collaborationInbox(request):
    incoming_requests = _sort_project_requests(
        ProjectRequest.objects.select_related('project', 'applicant', 'project__owner').filter(project__owner=request.user)
    )
    outgoing_requests = _sort_project_requests(
        ProjectRequest.objects.select_related('project', 'project__owner').filter(applicant=request.user)
    )
    owned_projects = _decorate_projects(
        request.user.project_set.select_related('topic', 'owner').prefetch_related('collaborators', 'collaboration_requests'),
        request.user,
    )
    joined_projects = _decorate_projects(
        Project.objects.select_related('owner', 'topic').prefetch_related('collaborators', 'collaboration_requests').filter(collaborators=request.user).exclude(owner=request.user).distinct(),
        request.user,
    )

    context = {
        'incoming_requests': incoming_requests,
        'outgoing_requests': outgoing_requests,
        'owned_projects': owned_projects,
        'joined_projects': joined_projects,
        'incoming_pending_count': sum(1 for item in incoming_requests if item.status == ProjectRequest.PENDING),
        'outgoing_pending_count': sum(1 for item in outgoing_requests if item.status == ProjectRequest.PENDING),
    }
    return render(request, 'base/collaboration_inbox.html', context)


@login_required(login_url='login')
def createChannel(request, pk):
    room = get_object_or_404(Room, id=pk)
    if request.user != room.host:
        return HttpResponse('Only the community host can create channels.', status=403)

    form = ChannelForm(request.POST or None)
    if request.method == 'POST':
        if form.is_valid():
            channel = form.save(commit=False)
            channel.room = room
            channel.save()
            messages.success(request, f'Channel #{channel.name} created.')
            return redirect(f"{reverse('room', kwargs={'pk': room.id})}?channel={channel.id}")
        messages.error(request, 'Please review the channel details and try again.')

    return render(request, 'base/channel_form.html', {
        'form': form,
        'room': room,
        'back_url': reverse('room', kwargs={'pk': room.id}),
    })


@login_required(login_url='login')
def createResource(request, pk):
    room = get_object_or_404(Room.objects.prefetch_related('participants'), id=pk)
    _ensure_default_channels(room)

    if request.user != room.host and not room.participants.filter(id=request.user.id).exists():
        room.participants.add(request.user)

    form = RoomResourceForm(
        request.POST or None,
        channel_choices=_channel_queryset(room),
    )
    selected_channel_id = request.GET.get('channel') or request.POST.get('channel')
    if request.method != 'POST' and selected_channel_id:
        form.fields['channel'].initial = selected_channel_id

    if request.method == 'POST':
        if form.is_valid():
            resource = form.save(commit=False)
            resource.room = room
            resource.created_by = request.user
            resource.save()
            messages.success(request, 'Resource added to the community board.')
            redirect_url = reverse('room', kwargs={'pk': room.id})
            if selected_channel_id:
                redirect_url = f'{redirect_url}?channel={selected_channel_id}'
            return redirect(redirect_url)
        messages.error(request, 'Please review the resource details and try again.')

    return render(request, 'base/resource_form.html', {
        'form': form,
        'room': room,
        'back_url': reverse('room', kwargs={'pk': room.id}),
    })


@login_required(login_url='login')
def createPost(request):
    if request.method != 'POST':
        return redirect('home')

    form = PostForm(request.POST)
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or reverse('home')

    if form.is_valid():
        post = form.save(commit=False)
        post.author = request.user
        post.save()

        verb = 'shared a new opportunity post' if post.is_opportunity else 'shared a new campus update'
        followers = request.user.follower_links.select_related('follower')
        for relationship in followers:
            _create_notification(
                recipient=relationship.follower,
                actor=request.user,
                notification_type=Notification.POST,
                verb=verb,
                post=post,
            )

        messages.success(request, 'Your post is now live on the campus feed.')
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)

    return redirect(next_url)


@login_required(login_url='login')
def togglePostLike(request, pk):
    post = get_object_or_404(Post, id=pk)
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or reverse('home')

    if request.method != 'POST':
        return redirect(next_url)

    existing_like = PostLike.objects.filter(user=request.user, post=post).first()

    if existing_like:
        existing_like.delete()
        Notification.objects.filter(
            recipient=post.author,
            actor=request.user,
            notification_type=Notification.LIKE,
            post=post,
        ).delete()
    else:
        PostLike.objects.create(user=request.user, post=post)
        _create_notification(
            recipient=post.author,
            actor=request.user,
            notification_type=Notification.LIKE,
            verb='liked your post',
            post=post,
        )

    return redirect(next_url)


@login_required(login_url='login')
def addPostComment(request, pk):
    post = get_object_or_404(Post, id=pk)
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or reverse('home')

    if request.method != 'POST':
        return redirect(next_url)

    form = PostCommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.user = request.user
        comment.post = post
        comment.save()

        _create_notification(
            recipient=post.author,
            actor=request.user,
            notification_type=Notification.COMMENT,
            verb='commented on your post',
            post=post,
            comment=comment,
        )
        messages.success(request, 'Comment added.')
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)

    return redirect(next_url)


@login_required(login_url='login')
def toggleFollow(request, pk):
    target = get_object_or_404(User, id=pk)
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or reverse('user-profile', kwargs={'pk': target.id})

    if request.method != 'POST':
        return redirect(next_url)

    if target == request.user:
        messages.error(request, 'You cannot follow your own profile.')
        return redirect(next_url)

    relationship = Follow.objects.filter(follower=request.user, following=target).first()
    if relationship:
        relationship.delete()
        Notification.objects.filter(
            recipient=target,
            actor=request.user,
            notification_type=Notification.FOLLOW,
        ).delete()
        messages.success(request, f'You unfollowed {target.display_name}.')
    else:
        Follow.objects.create(follower=request.user, following=target)
        _create_notification(
            recipient=target,
            actor=request.user,
            notification_type=Notification.FOLLOW,
            verb='started following you',
        )
        messages.success(request, f'You are now following {target.display_name}.')

    return redirect(next_url)


@login_required(login_url='login')
def notificationsPage(request):
    notifications = request.user.notifications.select_related('actor', 'post', 'post__author', 'comment', 'project', 'project__owner')
    notifications.filter(is_read=False).update(is_read=True)
    return render(request, 'base/notifications.html', {'notifications': notifications})


@login_required(login_url='login')
def roadmapPage(request):
    roadmap_history = request.user.roadmap_sessions.all()[:6]
    selected_session = None
    selected_session_id = request.GET.get('session')
    ai_status = get_ai_provider_status()

    if selected_session_id:
        selected_session = get_object_or_404(
            RoadmapSession.objects.filter(user=request.user),
            id=selected_session_id,
        )
    elif roadmap_history:
        selected_session = roadmap_history[0]

    form = RoadmapRequestForm(request.POST or None)

    if request.method == 'POST':
        if form.is_valid():
            try:
                roadmap_payload = generate_roadmap_for_user(request.user, form.cleaned_data)
            except RoadmapGenerationError as exc:
                messages.error(request, str(exc))
            else:
                session = RoadmapSession.objects.create(
                    user=request.user,
                    goal=form.cleaned_data['goal'],
                    target_role=form.cleaned_data.get('target_role', '').strip(),
                    experience_level=form.cleaned_data['experience_level'],
                    weekly_hours=form.cleaned_data['weekly_hours'],
                    include_profile_context=form.cleaned_data.get('include_profile_context', False),
                    include_activity_context=form.cleaned_data.get('include_activity_context', False),
                    include_network_context=form.cleaned_data.get('include_network_context', False),
                    context_snapshot=roadmap_payload['context_snapshot'],
                    roadmap=roadmap_payload['roadmap'],
                    recommended_people=roadmap_payload['recommended_people'],
                    provider=roadmap_payload['provider'],
                    model_name=roadmap_payload['model_name'],
                    status=RoadmapSession.READY,
                    error_message=roadmap_payload.get('error_message', ''),
                )
                if roadmap_payload.get('error_message'):
                    messages.warning(request, roadmap_payload['error_message'])
                else:
                    messages.success(request, 'Your roadmap is ready.')
                return redirect(f"{reverse('ai-roadmap')}?session={session.id}")
        else:
            messages.error(request, 'Please review the roadmap form and try again.')

    recommended_people = _hydrate_recommended_people(
        selected_session.recommended_people if selected_session else [],
        request.user,
    )

    context = {
        'roadmap_form': form,
        'selected_session': selected_session,
        'roadmap_history': roadmap_history,
        'recommended_people': recommended_people,
        'ai_provider_label': ai_status['label'],
        'ai_provider_ready': ai_status['ready'],
        'ai_provider_model': ai_status['model'],
        'provider_status': (
            f"{selected_session.provider} - {selected_session.model_name}"
            if selected_session and selected_session.model_name
            else ''
        ),
    }
    return render(request, 'base/roadmap.html', context)


@login_required(login_url='login')
def updateRoom(request, pk):
    room = get_object_or_404(Room, id=pk)
    form = RoomForm(request.POST or None, instance=room)
    topics = _topic_list(limit=12)

    if request.user != room.host:
        return HttpResponse('You are not allowed here.', status=403)

    if request.method == 'POST':
        topic = _resolve_topic(request.POST.get('topic', ''))
        if topic is None:
            messages.error(request, 'Choose or create a domain for the community.')
        elif form.is_valid():
            updated_room = form.save(commit=False)
            updated_room.topic = topic
            updated_room.host = request.user
            updated_room.save()
            _ensure_default_channels(updated_room)
            messages.success(request, 'Community updated successfully.')
            return redirect('room', pk=updated_room.id)
        else:
            messages.error(request, 'Please review the form and try again.')

    context = {
        'form': form,
        'topics': topics,
        'room': room,
        'back_url': request.META.get('HTTP_REFERER') or reverse('room', kwargs={'pk': room.id}),
    }
    return render(request, 'base/room_form.html', context)


@login_required(login_url='login')
def deleteRoom(request, pk):
    room = get_object_or_404(Room, id=pk)

    if request.user != room.host:
        return HttpResponse('You are not allowed here.', status=403)

    if request.method == 'POST':
        room.delete()
        messages.success(request, 'Community deleted.')
        return redirect('home')
    return render(request, 'base/delete.html', {
        'obj': room,
        'back_url': request.META.get('HTTP_REFERER') or reverse('room', kwargs={'pk': room.id}),
    })


@login_required(login_url='login')
def deleteMessage(request, pk):
    message = get_object_or_404(Message, id=pk)

    if request.user != message.user:
        return HttpResponse('You are not allowed here.', status=403)

    if request.method == 'POST':
        message.delete()
        messages.success(request, 'Message deleted.')
        return redirect('room', pk=message.room.id)
    return render(request, 'base/delete.html', {
        'obj': message,
        'back_url': request.META.get('HTTP_REFERER') or reverse('room', kwargs={'pk': message.room.id}),
    })


@login_required(login_url='login')
def updateUser(request):
    user = request.user
    form = UserForm(request.POST or None, request.FILES or None, instance=user)

    if request.method == 'POST':
        if form.is_valid():
            profile = form.save(commit=False)
            profile.username = profile.username.lower()
            profile.email = profile.email.lower()
            profile.save()
            messages.success(request, 'Profile updated successfully.')
            return redirect('user-profile', pk=user.id)
        messages.error(request, 'Please fix the highlighted fields and try again.')

    return render(request, 'base/update-user.html', {'form': form})


def developersPage(request):
    q = _get_query(request)
    developers = _decorate_developers(_developer_queryset(q), request.user)

    context = {
        'developers': developers,
        'q': q,
        'developer_count': len(developers),
        'mentor_count': sum(1 for developer in developers if developer.is_open_to_mentor),
    }
    return render(request, 'base/developers.html', context)


def topicsPage(request):
    q = _get_query(request)
    topics = [topic for topic in _topic_list(limit=999) if q.lower() in topic.name.lower()]
    return render(request, 'base/topics.html', {'topics': topics, 'q': q})


def activityPage(request):
    room_messages = Message.objects.select_related('user', 'room').order_by('-created')
    return render(request, 'base/activity.html', {'room_messages': room_messages})
