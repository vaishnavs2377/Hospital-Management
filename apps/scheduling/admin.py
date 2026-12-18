from django.contrib import admin
from .models import Holiday, Leave, Slot, WorkingHours

admin.site.register(WorkingHours)
admin.site.register(Leave)
admin.site.register(Holiday)
admin.site.register(Slot)
