from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('base', '0007_project_collaboration'),
    ]

    operations = [
        migrations.CreateModel(
            name='RoadmapSession',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('goal', models.TextField()),
                ('target_role', models.CharField(blank=True, max_length=160)),
                ('experience_level', models.CharField(choices=[('beginner', 'Beginner'), ('intermediate', 'Intermediate'), ('advanced', 'Advanced')], default='beginner', max_length=20)),
                ('weekly_hours', models.PositiveSmallIntegerField(default=5)),
                ('include_profile_context', models.BooleanField(default=True)),
                ('include_activity_context', models.BooleanField(default=True)),
                ('include_network_context', models.BooleanField(default=True)),
                ('context_snapshot', models.JSONField(blank=True, default=dict)),
                ('roadmap', models.JSONField(blank=True, default=dict)),
                ('recommended_people', models.JSONField(blank=True, default=list)),
                ('provider', models.CharField(default='gemini', max_length=30)),
                ('model_name', models.CharField(blank=True, max_length=80)),
                ('status', models.CharField(choices=[('ready', 'Ready'), ('error', 'Error')], default='ready', max_length=20)),
                ('error_message', models.CharField(blank=True, max_length=255)),
                ('updated', models.DateTimeField(auto_now=True)),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='roadmap_sessions', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-created'],
            },
        ),
    ]
