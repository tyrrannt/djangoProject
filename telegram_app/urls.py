from django.urls import path

from telegram_app.views import (
    json_view,
    telegram_binding_create_api,
    telegram_binding_unlink_api,
    xml_view,
)

app_name = 'telegram_app'
urlpatterns = [
    path('json/', json_view, name='json'),
    path('xml/', xml_view, name='xml'),
    path('api/binding/create/', telegram_binding_create_api, name='telegram_binding_create_api'),
    path('api/binding/unlink/', telegram_binding_unlink_api, name='telegram_binding_unlink_api'),
    # path(WEBHOOK_PATH, telegram, name='webhook'),
]
