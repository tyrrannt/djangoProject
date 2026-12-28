# -*- coding: utf-8 -*-
from django.urls import path

from max_app import views

app_name = "max_app"

urlpatterns = [
    path("api/binding/create/", views.max_binding_create_api, name="max_binding_create_api"),
    path("api/binding/unlink/", views.max_binding_unlink_api, name="max_binding_unlink_api"),
]
