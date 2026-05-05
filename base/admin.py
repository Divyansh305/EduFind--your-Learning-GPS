from django.contrib import admin

# Register your models here.

from .models import Channel, Follow, Message, Notification, Post, PostComment, PostLike, Project, ProjectRequest, Room, RoomResource, Topic, User

admin.site.register(User)
admin.site.register(Room)
admin.site.register(Channel)
admin.site.register(Topic)
admin.site.register(Message)
admin.site.register(Project)
admin.site.register(ProjectRequest)
admin.site.register(RoomResource)
admin.site.register(Follow)
admin.site.register(Post)
admin.site.register(PostLike)
admin.site.register(PostComment)
admin.site.register(Notification)
