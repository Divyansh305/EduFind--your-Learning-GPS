from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def create_default_channels(apps, schema_editor):
    Room = apps.get_model('base', 'Room')
    Channel = apps.get_model('base', 'Channel')

    defaults = [
        ('general', 'general', 'Main discussion for the community.'),
        ('announcements', 'announcements', 'Important updates from the host or leads.'),
        ('help-desk', 'help', 'Ask questions and unblock each other.'),
        ('resources', 'resources', 'Share roadmaps, docs, and useful links.'),
    ]

    for room in Room.objects.all():
        existing_names = set(Channel.objects.filter(room=room).values_list('name', flat=True))
        for name, channel_type, description in defaults:
            if name not in existing_names:
                Channel.objects.create(
                    room=room,
                    name=name,
                    channel_type=channel_type,
                    description=description,
                )


class Migration(migrations.Migration):

    dependencies = [
        ('base', '0005_social_network'),
    ]

    operations = [
        migrations.CreateModel(
            name='Channel',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=80)),
                ('description', models.CharField(blank=True, max_length=255)),
                ('channel_type', models.CharField(choices=[('general', 'General'), ('announcements', 'Announcements'), ('help', 'Help'), ('resources', 'Resources')], default='general', max_length=20)),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('room', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='channels', to='base.room')),
            ],
            options={
                'ordering': ['created', 'name'],
            },
        ),
        migrations.AddField(
            model_name='message',
            name='channel',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='messages', to='base.channel'),
        ),
        migrations.CreateModel(
            name='RoomResource',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=200)),
                ('description', models.TextField(blank=True)),
                ('link', models.URLField()),
                ('updated', models.DateTimeField(auto_now=True)),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('channel', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='resources', to='base.channel')),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='shared_resources', to=settings.AUTH_USER_MODEL)),
                ('room', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='resources', to='base.room')),
            ],
            options={
                'ordering': ['-created'],
            },
        ),
        migrations.AddConstraint(
            model_name='channel',
            constraint=models.UniqueConstraint(fields=('room', 'name'), name='unique_room_channel_name'),
        ),
        migrations.RunPython(create_default_channels, migrations.RunPython.noop),
    ]
