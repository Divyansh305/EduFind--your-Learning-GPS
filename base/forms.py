from django import forms
from django.forms import ModelForm
from django.contrib.auth.forms import UserCreationForm
from .models import Channel, Post, PostComment, Project, ProjectRequest, Room, RoomResource, User


class MyUserCreationForm(UserCreationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        placeholders = {
            'name': 'Your full name',
            'username': 'campus-handle',
            'email': 'you@college.edu',
            'password1': 'Create a strong password',
            'password2': 'Repeat your password',
        }
        for field_name, field in self.fields.items():
            field.help_text = None
            field.widget.attrs.update({
                'placeholder': placeholders.get(field_name, ''),
                'autocomplete': 'off',
            })

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = user.username.lower()
        user.email = self.cleaned_data['email']
        if commit:
            user.save()
        return user

    class Meta:
        model = User
        fields = ['name', 'username', 'email', 'password1', 'password2']


class RoomForm(ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['name'].widget.attrs.update({
            'placeholder': 'e.g. Web Dev Circle',
        })
        self.fields['description'].widget.attrs.update({
            'placeholder': 'What kind of builders should join this community?',
            'rows': 5,
        })

    class Meta:
        model = Room
        fields = '__all__'
        exclude = ['host', 'participants', 'topic']


class UserForm(ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        placeholders = {
            'name': 'Your full name',
            'username': 'campus-handle',
            'email': 'you@college.edu',
            'headline': 'Full-stack developer | AI club lead | Hackathon finalist',
            'campus': 'Your college or campus',
            'branch': 'CSE, IT, ECE...',
            'year': '2nd Year',
            'skills': 'Python, Django, React, UI Design',
            'github': 'https://github.com/username',
            'linkedin': 'https://linkedin.com/in/username',
            'bio': 'Tell people what you build, what you care about, and how they can reach out.',
        }
        for field_name, field in self.fields.items():
            field.widget.attrs.update({
                'placeholder': placeholders.get(field_name, ''),
            })

        self.fields['avatar'].widget.attrs.update({
            'id': 'avatar',
            'accept': 'image/*',
        })
        self.fields['bio'].widget.attrs.update({'rows': 5})
        self.fields['is_open_to_mentor'].label = 'Open to mentoring juniors'

    class Meta:
        model = User
        fields = [
            'avatar',
            'name',
            'username',
            'email',
            'headline',
            'campus',
            'branch',
            'year',
            'skills',
            'github',
            'linkedin',
            'is_open_to_mentor',
            'bio',
        ]


class ProjectForm(ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['title'].widget.attrs.update({
            'placeholder': 'Smart attendance tracker',
        })
        self.fields['summary'].widget.attrs.update({
            'placeholder': 'What problem does this solve and what makes it useful on campus?',
            'rows': 5,
        })
        self.fields['stack'].widget.attrs.update({
            'placeholder': 'Django, React, PostgreSQL',
        })
        self.fields['collaboration_needs'].widget.attrs.update({
            'placeholder': 'Need frontend help, testing support, deployment help, UI polish...',
            'rows': 4,
        })
        self.fields['github_url'].widget.attrs.update({
            'placeholder': 'https://github.com/username/project',
        })
        self.fields['demo_url'].widget.attrs.update({
            'placeholder': 'https://your-project-demo.com',
        })
        self.fields['looking_for_collaborators'].label = 'Open to collaborators'
        self.fields['collaboration_needs'].label = 'What help do you need from collaborators?'

    class Meta:
        model = Project
        fields = ['title', 'topic', 'summary', 'stack', 'collaboration_needs', 'github_url', 'demo_url', 'looking_for_collaborators']


class PostForm(ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['body'].widget.attrs.update({
            'placeholder': 'Share a project update, ask for collaborators, or post an opportunity. Use #tags.',
            'rows': 4,
        })
        self.fields['link'].widget.attrs.update({
            'placeholder': 'Optional link to GitHub, event page, or resource',
        })
        self.fields['is_opportunity'].label = 'Mark as opportunity post'

    def clean_body(self):
        body = self.cleaned_data['body'].strip()
        if len(body) < 12:
            raise forms.ValidationError('Write a bit more context so others know how to respond.')
        return body

    class Meta:
        model = Post
        fields = ['body', 'topic', 'link', 'is_opportunity']


class PostCommentForm(ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['body'].widget.attrs.update({
            'placeholder': 'Reply with advice, interest, or a helpful resource...',
            'rows': 2,
        })

    def clean_body(self):
        body = self.cleaned_data['body'].strip()
        if not body:
            raise forms.ValidationError('Comment cannot be empty.')
        return body

    class Meta:
        model = PostComment
        fields = ['body']


class RoadmapRequestForm(forms.Form):
    EXPERIENCE_CHOICES = [
        ('beginner', 'Beginner'),
        ('intermediate', 'Intermediate'),
        ('advanced', 'Advanced'),
    ]

    goal = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 4}),
        help_text='Describe what you want to start, switch into, or become better at.',
    )
    target_role = forms.CharField(required=False, max_length=160)
    experience_level = forms.ChoiceField(choices=EXPERIENCE_CHOICES, initial='beginner')
    weekly_hours = forms.IntegerField(min_value=1, max_value=40, initial=5)
    include_profile_context = forms.BooleanField(required=False, initial=True)
    include_activity_context = forms.BooleanField(required=False, initial=True)
    include_network_context = forms.BooleanField(required=False, initial=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['goal'].widget.attrs.update({
            'placeholder': "Example: I'm thinking of starting Python for backend development and want a clear 8-week roadmap.",
        })
        self.fields['target_role'].widget.attrs.update({
            'placeholder': 'Backend developer, AI/ML learner, placement prep, hackathon builder...',
        })
        self.fields['weekly_hours'].widget.attrs.update({
            'placeholder': '5',
        })
        self.fields['include_profile_context'].label = 'Use my profile details and skills'
        self.fields['include_activity_context'].label = 'Use my projects, posts, and communities'
        self.fields['include_network_context'].label = 'Use who I follow and mentor availability'

    def clean_goal(self):
        goal = self.cleaned_data['goal'].strip()
        if len(goal) < 12:
            raise forms.ValidationError('Add a little more detail so the roadmap can be tailored well.')
        return goal


class ChannelForm(ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['name'].widget.attrs.update({
            'placeholder': 'e.g. internships',
        })
        self.fields['description'].widget.attrs.update({
            'placeholder': 'What belongs in this channel?',
        })

    class Meta:
        model = Channel
        fields = ['name', 'channel_type', 'description']


class ProjectRequestForm(ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['message'].widget.attrs.update({
            'placeholder': 'Explain what you can contribute, your stack, and why you want to join this project.',
            'rows': 4,
        })

    def clean_message(self):
        message = self.cleaned_data['message'].strip()
        if len(message) < 12:
            raise forms.ValidationError('Add a little more detail so the owner can review your request properly.')
        return message

    class Meta:
        model = ProjectRequest
        fields = ['message']


class RoomResourceForm(ModelForm):
    def __init__(self, *args, **kwargs):
        channel_choices = kwargs.pop('channel_choices', None)
        super().__init__(*args, **kwargs)
        self.fields['title'].widget.attrs.update({
            'placeholder': 'Frontend roadmap',
        })
        self.fields['description'].widget.attrs.update({
            'placeholder': 'Why is this link useful for the community?',
            'rows': 4,
        })
        self.fields['link'].widget.attrs.update({
            'placeholder': 'https://...',
        })
        if channel_choices is not None:
            self.fields['channel'].queryset = channel_choices
        self.fields['channel'].required = False
        self.fields['channel'].empty_label = 'Shared across the whole community'

    class Meta:
        model = RoomResource
        fields = ['title', 'channel', 'description', 'link']
