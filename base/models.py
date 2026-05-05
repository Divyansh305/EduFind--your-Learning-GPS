from django.db import models
from django.contrib.auth.models import AbstractUser
import re


class User(AbstractUser):
    name = models.CharField(max_length=200, null=True)
    email = models.EmailField(unique=True, null=True)
    headline = models.CharField(max_length=255, blank=True)
    bio = models.TextField(null=True)
    campus = models.CharField(max_length=200, blank=True)
    branch = models.CharField(max_length=120, blank=True)
    year = models.CharField(max_length=50, blank=True)
    skills = models.CharField(max_length=255, blank=True)
    github = models.URLField(blank=True)
    linkedin = models.URLField(blank=True)
    is_open_to_mentor = models.BooleanField(default=False)

    avatar = models.ImageField(null=True, default="avatar.svg")

    USERNAME_FIELD = 'username'
    REQUIRED_FIELDS = []

    @property
    def display_name(self):
        return self.name or self.username

    @property
    def skills_list(self):
        return [skill.strip() for skill in self.skills.split(',') if skill.strip()]

    @property
    def follower_count(self):
        return self.follower_links.count()

    @property
    def following_count(self):
        return self.following_links.count()

    @property
    def unread_notifications_count(self):
        return self.notifications.filter(is_read=False).count()

    @property
    def pending_collaboration_requests_count(self):
        return ProjectRequest.objects.filter(
            project__owner=self,
            status=ProjectRequest.PENDING,
        ).count()


class Topic(models.Model):
    name = models.CharField(max_length=200)

    def __str__(self):
        return self.name


class Room(models.Model):
    host = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    topic = models.ForeignKey(Topic, on_delete=models.SET_NULL, null=True)
    name = models.CharField(max_length=200)
    description = models.TextField(null=True, blank=True)
    participants = models.ManyToManyField(
        User, related_name='participants', blank=True)
    updated = models.DateTimeField(auto_now=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-updated', '-created']

    def __str__(self):
        return self.name

    @property
    def member_count(self):
        return self.participants.count()


class Channel(models.Model):
    GENERAL = 'general'
    ANNOUNCEMENTS = 'announcements'
    HELP = 'help'
    RESOURCES = 'resources'

    TYPE_CHOICES = [
        (GENERAL, 'General'),
        (ANNOUNCEMENTS, 'Announcements'),
        (HELP, 'Help'),
        (RESOURCES, 'Resources'),
    ]

    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='channels')
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=255, blank=True)
    channel_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=GENERAL)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created', 'name']
        constraints = [
            models.UniqueConstraint(fields=['room', 'name'], name='unique_room_channel_name'),
        ]

    def __str__(self):
        return f'{self.room.name} - {self.name}'


class Project(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    topic = models.ForeignKey(Topic, on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField(max_length=200)
    summary = models.TextField()
    stack = models.CharField(max_length=255, blank=True)
    collaboration_needs = models.TextField(blank=True, default='')
    github_url = models.URLField(blank=True)
    demo_url = models.URLField(blank=True)
    looking_for_collaborators = models.BooleanField(default=False)
    collaborators = models.ManyToManyField(
        User,
        related_name='collaborating_projects',
        blank=True,
    )
    updated = models.DateTimeField(auto_now=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-updated', '-created']

    def __str__(self):
        return self.title

    @property
    def stack_list(self):
        return [item.strip() for item in self.stack.split(',') if item.strip()]

    @property
    def collaborator_count(self):
        return self.collaborators.count()


class ProjectRequest(models.Model):
    PENDING = 'pending'
    ACCEPTED = 'accepted'
    DECLINED = 'declined'

    STATUS_CHOICES = [
        (PENDING, 'Pending'),
        (ACCEPTED, 'Accepted'),
        (DECLINED, 'Declined'),
    ]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='collaboration_requests')
    applicant = models.ForeignKey(User, on_delete=models.CASCADE, related_name='project_requests')
    message = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    updated = models.DateTimeField(auto_now=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-updated', '-created']
        constraints = [
            models.UniqueConstraint(fields=['project', 'applicant'], name='unique_project_request'),
        ]

    def __str__(self):
        return f'{self.applicant.username} -> {self.project.title}'


class Follow(models.Model):
    follower = models.ForeignKey(User, on_delete=models.CASCADE, related_name='following_links')
    following = models.ForeignKey(User, on_delete=models.CASCADE, related_name='follower_links')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created']
        constraints = [
            models.UniqueConstraint(fields=['follower', 'following'], name='unique_follow_relationship'),
        ]

    def __str__(self):
        return f'{self.follower.username} -> {self.following.username}'


class Post(models.Model):
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name='posts')
    topic = models.ForeignKey(Topic, on_delete=models.SET_NULL, null=True, blank=True, related_name='posts')
    body = models.TextField()
    link = models.URLField(blank=True)
    is_opportunity = models.BooleanField(default=False)
    updated = models.DateTimeField(auto_now=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created']

    def __str__(self):
        return self.body[:50]

    @property
    def hashtags(self):
        tags = re.findall(r'#([A-Za-z0-9_]+)', self.body)
        seen = []
        for tag in tags:
            lowered = tag.lower()
            if lowered not in seen:
                seen.append(lowered)
        return seen

    @property
    def like_count(self):
        return self.likes.count()

    @property
    def comment_count(self):
        return self.comments.count()


class PostLike(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='liked_posts')
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='likes')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created']
        constraints = [
            models.UniqueConstraint(fields=['user', 'post'], name='unique_post_like'),
        ]

    def __str__(self):
        return f'{self.user.username} liked {self.post_id}'


class PostComment(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='post_comments')
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='comments')
    body = models.TextField()
    updated = models.DateTimeField(auto_now=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created']

    def __str__(self):
        return self.body[:50]


class Notification(models.Model):
    FOLLOW = 'follow'
    LIKE = 'like'
    COMMENT = 'comment'
    POST = 'post'
    PROJECT = 'project'

    TYPE_CHOICES = [
        (FOLLOW, 'Follow'),
        (LIKE, 'Like'),
        (COMMENT, 'Comment'),
        (POST, 'Post'),
        (PROJECT, 'Project'),
    ]

    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='generated_notifications')
    post = models.ForeignKey(Post, on_delete=models.CASCADE, null=True, blank=True, related_name='notifications')
    comment = models.ForeignKey(PostComment, on_delete=models.CASCADE, null=True, blank=True, related_name='notifications')
    project = models.ForeignKey(Project, on_delete=models.CASCADE, null=True, blank=True, related_name='notifications')
    notification_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    verb = models.CharField(max_length=120)
    is_read = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created']

    def __str__(self):
        actor = self.actor.display_name if self.actor else 'Someone'
        return f'{actor} {self.verb}'


class RoadmapSession(models.Model):
    BEGINNER = 'beginner'
    INTERMEDIATE = 'intermediate'
    ADVANCED = 'advanced'

    LEVEL_CHOICES = [
        (BEGINNER, 'Beginner'),
        (INTERMEDIATE, 'Intermediate'),
        (ADVANCED, 'Advanced'),
    ]

    READY = 'ready'
    ERROR = 'error'

    STATUS_CHOICES = [
        (READY, 'Ready'),
        (ERROR, 'Error'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='roadmap_sessions')
    goal = models.TextField()
    target_role = models.CharField(max_length=160, blank=True)
    experience_level = models.CharField(max_length=20, choices=LEVEL_CHOICES, default=BEGINNER)
    weekly_hours = models.PositiveSmallIntegerField(default=5)
    include_profile_context = models.BooleanField(default=True)
    include_activity_context = models.BooleanField(default=True)
    include_network_context = models.BooleanField(default=True)
    context_snapshot = models.JSONField(default=dict, blank=True)
    roadmap = models.JSONField(default=dict, blank=True)
    recommended_people = models.JSONField(default=list, blank=True)
    provider = models.CharField(max_length=30, default='gemini')
    model_name = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=READY)
    error_message = models.CharField(max_length=255, blank=True)
    updated = models.DateTimeField(auto_now=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created']

    def __str__(self):
        return f'{self.user.username} roadmap - {self.goal[:40]}'


class Message(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    room = models.ForeignKey(Room, on_delete=models.CASCADE)
    channel = models.ForeignKey(Channel, on_delete=models.SET_NULL, null=True, blank=True, related_name='messages')
    body = models.TextField()
    updated = models.DateTimeField(auto_now=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-updated', '-created']

    def __str__(self):
        return self.body[0:50]


class RoomResource(models.Model):
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='resources')
    channel = models.ForeignKey(Channel, on_delete=models.SET_NULL, null=True, blank=True, related_name='resources')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    link = models.URLField()
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='shared_resources')
    updated = models.DateTimeField(auto_now=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created']

    def __str__(self):
        return self.title
