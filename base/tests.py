from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from .forms import MyUserCreationForm
from .models import Channel, Follow, Message, Notification, Post, PostLike, Project, ProjectRequest, RoadmapSession, Room, RoomResource, Topic, User


class EduFindViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='builder',
            email='builder@example.com',
            password='strong-pass-123',
            name='Campus Builder',
        )
        self.other_user = User.objects.create_user(
            username='mentor',
            email='mentor@example.com',
            password='strong-pass-123',
            name='Helpful Mentor',
            is_open_to_mentor=True,
        )
        self.topic = Topic.objects.create(name='Web Development')
        self.room = Room.objects.create(
            host=self.other_user,
            topic=self.topic,
            name='Frontend Club',
            description='Design and code together.',
        )
        Project.objects.create(
            owner=self.other_user,
            topic=self.topic,
            title='Campus Event Portal',
            summary='A portal for student event discovery.',
            stack='Django, React',
            collaboration_needs='Need backend and deployment help.',
            looking_for_collaborators=True,
        )

    def test_registration_form_rejects_duplicate_email_case_insensitive(self):
        form = MyUserCreationForm(data={
            'name': 'Another User',
            'username': 'another',
            'email': 'BUILDER@example.com',
            'password1': 'different-pass-123',
            'password2': 'different-pass-123',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('email', form.errors)

    def test_blank_room_message_is_not_saved(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse('room', args=[self.room.id]),
            {'body': '   '},
            follow=True,
        )

        self.assertContains(response, 'Write a message before posting.')
        self.assertEqual(Message.objects.count(), 0)

    def test_create_project_assigns_logged_in_owner(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse('create-project'), {
            'title': 'Placement Prep Tracker',
            'topic': self.topic.id,
            'summary': 'Tracks daily prep goals for students.',
            'stack': 'Django, HTMX',
            'github_url': '',
            'demo_url': '',
            'looking_for_collaborators': 'on',
        })

        self.assertEqual(response.status_code, 302)
        project = Project.objects.get(title='Placement Prep Tracker')
        self.assertEqual(project.owner, self.user)

    def test_home_search_surfaces_matching_projects(self):
        response = self.client.get(reverse('home'), {'q': 'React'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Campus search')
        self.assertContains(response, 'Matching Projects')
        self.assertContains(response, 'Campus Event Portal')

    def test_home_search_surfaces_matching_communities_and_people(self):
        response = self.client.get(reverse('home'), {'q': 'Frontend'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Campus search')
        self.assertContains(response, 'Matching Communities')
        self.assertContains(response, 'Frontend Club')

    def test_domain_browse_shows_matching_communities_and_chats(self):
        Message.objects.create(
            user=self.user,
            room=self.room,
            body='This frontend thread should appear in the domain workspace.',
        )

        response = self.client.get(reverse('home'), {'domain': self.topic.name})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Domain workspace')
        self.assertContains(response, 'Frontend Club')
        self.assertContains(response, 'This frontend thread should appear')
        self.assertContains(response, 'Recent Chats')

    def test_create_post_notifies_followers(self):
        Follow.objects.create(follower=self.user, following=self.other_user)
        self.client.force_login(self.other_user)

        response = self.client.post(reverse('create-post'), {
            'body': 'Looking for a #frontend collaborator for our campus portal.',
            'topic': self.topic.id,
            'link': '',
            'is_opportunity': 'on',
        })

        self.assertEqual(response.status_code, 302)
        post = Post.objects.get(author=self.other_user)
        self.assertTrue(post.is_opportunity)
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.user,
                actor=self.other_user,
                notification_type=Notification.POST,
                post=post,
            ).exists()
        )

    def test_like_post_creates_notification_for_author(self):
        post = Post.objects.create(
            author=self.other_user,
            topic=self.topic,
            body='We just deployed our #web app.',
        )
        self.client.force_login(self.user)

        response = self.client.post(reverse('like-post', args=[post.id]))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(PostLike.objects.filter(user=self.user, post=post).exists())
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.other_user,
                actor=self.user,
                notification_type=Notification.LIKE,
                post=post,
            ).exists()
        )

    def test_follow_toggle_creates_relationship_and_notification(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse('toggle-follow', args=[self.other_user.id]))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(Follow.objects.filter(follower=self.user, following=self.other_user).exists())
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.other_user,
                actor=self.user,
                notification_type=Notification.FOLLOW,
            ).exists()
        )

    def test_room_page_creates_default_channels_for_existing_room(self):
        response = self.client.get(reverse('room', args=[self.room.id]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Channel.objects.filter(room=self.room).count(), 4)

    def test_posting_room_message_assigns_selected_channel(self):
        self.client.force_login(self.user)
        self.client.get(reverse('room', args=[self.room.id]))
        channel = Channel.objects.get(room=self.room, name='help-desk')

        response = self.client.post(
            f"{reverse('room', args=[self.room.id])}?channel={channel.id}",
            {'body': 'Can someone review our API design?'},
        )

        self.assertEqual(response.status_code, 302)
        message = Message.objects.get(body='Can someone review our API design?')
        self.assertEqual(message.channel, channel)

    def test_create_resource_adds_shared_link_to_room(self):
        self.client.force_login(self.user)
        self.client.get(reverse('room', args=[self.room.id]))
        channel = Channel.objects.get(room=self.room, name='resources')

        response = self.client.post(reverse('create-resource', args=[self.room.id]), {
            'title': 'Django roadmap',
            'channel': channel.id,
            'description': 'A good roadmap for backend contributors.',
            'link': 'https://example.com/django-roadmap',
        })

        self.assertEqual(response.status_code, 302)
        resource = RoomResource.objects.get(title='Django roadmap')
        self.assertEqual(resource.room, self.room)
        self.assertEqual(resource.channel, channel)

    def test_request_project_collaboration_creates_pending_request(self):
        project = Project.objects.get(title='Campus Event Portal')
        self.client.force_login(self.user)

        response = self.client.post(reverse('request-project-collaboration', args=[project.id]), {
            'message': 'I can help with Django APIs and deployment for this campus portal.',
        })

        self.assertEqual(response.status_code, 302)
        collaboration_request = ProjectRequest.objects.get(project=project, applicant=self.user)
        self.assertEqual(collaboration_request.status, ProjectRequest.PENDING)
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.other_user,
                actor=self.user,
                notification_type=Notification.PROJECT,
                project=project,
            ).exists()
        )

    def test_owner_can_accept_project_collaboration_request(self):
        project = Project.objects.get(title='Campus Event Portal')
        collaboration_request = ProjectRequest.objects.create(
            project=project,
            applicant=self.user,
            message='I can help with React and testing.',
        )
        self.client.force_login(self.other_user)

        response = self.client.post(
            reverse('manage-project-request', args=[project.id, collaboration_request.id, 'accept']),
            {'next': reverse('project-detail', args=[project.id])},
        )

        self.assertEqual(response.status_code, 302)
        collaboration_request.refresh_from_db()
        self.assertEqual(collaboration_request.status, ProjectRequest.ACCEPTED)
        self.assertTrue(project.collaborators.filter(id=self.user.id).exists())

    def test_collaboration_inbox_lists_pending_incoming_requests(self):
        project = Project.objects.get(title='Campus Event Portal')
        ProjectRequest.objects.create(
            project=project,
            applicant=self.user,
            message='I can contribute backend APIs and documentation.',
        )
        self.client.force_login(self.other_user)

        response = self.client.get(reverse('collaboration-inbox'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Campus Event Portal')
        self.assertContains(response, 'Pending')

    @patch('base.views.generate_roadmap_for_user')
    def test_logged_in_user_can_generate_ai_roadmap_session(self, mocked_generate):
        mocked_generate.return_value = {
            'context_snapshot': {
                'goal': 'I want to start Python for backend development.',
                'target_role': 'Backend developer',
                'weekly_hours': 5,
            },
            'roadmap': {
                'headline': 'Python backend roadmap',
                'roadmap_summary': 'A practical 8-week backend roadmap for a college student.',
                'skill_keywords': ['python', 'django', 'git'],
                'people_search_terms': ['python backend', 'mentor'],
                'mentor_signals': ['Open to mentor', 'Visible Django projects'],
                'starter_projects': [
                    {
                        'title': 'Student API',
                        'description': 'Build a simple backend for student data.',
                        'stack_hint': 'Python, Django, SQLite',
                    },
                ],
                'roadmap_steps': [
                    {
                        'phase': 'Weeks 1-2',
                        'title': 'Learn Python basics',
                        'focus': 'Syntax, functions, and data structures.',
                        'deliverable': 'Daily practice repo',
                        'actions': ['Solve problems', 'Write notes'],
                    },
                ],
            },
            'recommended_people': [
                {
                    'id': self.other_user.id,
                    'reasons': ['Open to mentor', 'Matches python'],
                    'score': 12,
                },
            ],
            'provider': 'gemini',
            'model_name': 'gemini-2.5-flash',
            'error_message': '',
        }
        self.client.force_login(self.user)

        response = self.client.post(reverse('ai-roadmap'), {
            'goal': 'I want to start Python for backend development.',
            'target_role': 'Backend developer',
            'experience_level': 'beginner',
            'weekly_hours': 5,
            'include_profile_context': 'on',
            'include_activity_context': 'on',
            'include_network_context': 'on',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(RoadmapSession.objects.filter(user=self.user).exists())
        self.assertContains(response, 'Python backend roadmap')
        self.assertContains(response, 'Helpful Mentor')

    def test_roadmap_page_requires_login(self):
        response = self.client.get(reverse('ai-roadmap'))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response.url)
