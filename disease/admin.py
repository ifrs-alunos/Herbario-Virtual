from django.contrib import admin
from .models import *


# Register your models here.

class PhotoInline(admin.TabularInline):
	model = PhotoDisease


class DiseaseStateInline(admin.TabularInline):
	model = DiseaseState
	extra = 1


class DiseaseAdmin(admin.ModelAdmin):
	prepopulated_fields = {'slug': ('name_disease',)}
	list_display = ('name_disease', 'scientific_name_disease', 'culture_disease', 'state_names',)
	list_filter = ('culture_disease',)
	search_fields = ('name_disease', 'scientific_name_disease', 'symptoms_disease')
	inlines = [DiseaseStateInline, PhotoInline, ]

	@admin.display(description='Estados')
	def state_names(self, obj):
		return ", ".join(state.name for state in obj.states.all())

	def get_queryset(self, request):
		return super().get_queryset(request).prefetch_related('states')


admin.site.register(Region)
admin.site.register(Disease, DiseaseAdmin)


class DiseaseStateAdmin(admin.ModelAdmin):
	list_display = ('name', 'slug', 'disease',)
	list_filter = ('disease',)
	search_fields = ('name', 'disease__name_disease')
	list_select_related = ('disease',)


admin.site.register(DiseaseState, DiseaseStateAdmin)
admin.site.register(Culture)
admin.site.register(PhotoDisease)
