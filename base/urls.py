from django.urls import path
from . import views

urlpatterns = [
    path('login/', views.loginPage, name="login"),
    path('logout/', views.logoutUser, name="logout"),
    path('register/', views.registerPage, name="register"),

    path('', views.home, name="home"),
    path('developers/', views.developersPage, name="developers"),
    path('roadmap/', views.roadmapPage, name="ai-roadmap"),
    path('notifications/', views.notificationsPage, name="notifications"),
    path('collaboration-inbox/', views.collaborationInbox, name="collaboration-inbox"),
    path('room/<str:pk>/', views.room, name="room"),
    path('room/<str:pk>/channel/create/', views.createChannel, name="create-channel"),
    path('room/<str:pk>/resource/create/', views.createResource, name="create-resource"),
    path('profile/<str:pk>/', views.userProfile, name="user-profile"),
    path('project/<str:pk>/', views.projectDetail, name="project-detail"),
    path('project/<str:pk>/request/', views.requestProjectCollaboration, name="request-project-collaboration"),
    path('project/<str:pk>/request/<str:request_id>/<str:action>/', views.manageProjectRequest, name="manage-project-request"),
    path('post/create/', views.createPost, name="create-post"),
    path('post/<str:pk>/like/', views.togglePostLike, name="like-post"),
    path('post/<str:pk>/comment/', views.addPostComment, name="comment-post"),
    path('profile/<str:pk>/follow/', views.toggleFollow, name="toggle-follow"),

    path('create-room/', views.createRoom, name="create-room"),
    path('create-project/', views.createProject, name="create-project"),
    path('update-project/<str:pk>/', views.updateProject, name="update-project"),
    path('delete-project/<str:pk>/', views.deleteProject, name="delete-project"),
    path('update-room/<str:pk>/', views.updateRoom, name="update-room"),
    path('delete-room/<str:pk>/', views.deleteRoom, name="delete-room"),
    path('delete-message/<str:pk>/', views.deleteMessage, name="delete-message"),

    path('update-user/', views.updateUser, name="update-user"),

    path('topics/', views.topicsPage, name="topics"),
    path('activity/', views.activityPage, name="activity"),
]
