from django.contrib import admin

from .models import CardTemplate, Ceremony, Event, EventMember, Guest, MemberInvite, Payment, Plan


class CeremonyInline(admin.TabularInline):
    model = Ceremony
    extra = 0


class MemberInline(admin.TabularInline):
    model = EventMember
    extra = 0
    raw_id_fields = ["user"]


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["title", "event_type", "slug", "owner", "plan", "status", "created_at"]
    list_filter = ["event_type", "status", "plan"]
    search_fields = ["title", "slug", "owner__phone", "owner__name"]
    raw_id_fields = ["owner"]
    inlines = [CeremonyInline, MemberInline]


@admin.register(Guest)
class GuestAdmin(admin.ModelAdmin):
    list_display = ["name", "phone", "event", "status", "companions", "created_at"]
    list_filter = ["status"]
    search_fields = ["name", "phone", "event__title"]
    raw_id_fields = ["event", "user"]
    readonly_fields = ["qr_token"]


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ["name", "price", "max_guests", "qr_codes", "gallery", "video", "retention_months", "order"]


@admin.register(CardTemplate)
class CardTemplateAdmin(admin.ModelAdmin):
    list_display = ["name", "event_type", "style", "is_active"]
    list_filter = ["event_type", "is_active"]


class RefundFilter(admin.SimpleListFilter):
    title = "remboursement"
    parameter_name = "remboursement"

    def lookups(self, request, model_admin):
        return [("a_faire", "À rembourser"), ("fait", "Remboursé")]

    def queryset(self, request, queryset):
        if self.value() == "a_faire":
            return queryset.filter(refund_amount__gt=0, refunded_at__isnull=True)
        if self.value() == "fait":
            return queryset.filter(refunded_at__isnull=False)
        return queryset


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = [
        "reference", "event", "plan", "amount", "method", "status", "created_at", "paid_at", "refund_amount", "refunded_at",
    ]
    list_filter = [RefundFilter, "status", "method"]
    search_fields = ["reference", "provider_reference", "event__title"]
    readonly_fields = ["reference", "provider_reference", "paid_at", "created_at", "refund_amount"]
    actions = ["mark_refunded"]

    @admin.action(description="Marquer comme remboursé (après remboursement chez l'agrégateur)")
    def mark_refunded(self, request, queryset):
        from django.utils import timezone

        n = queryset.filter(refund_amount__gt=0, refunded_at__isnull=True).update(refunded_at=timezone.now())
        self.message_user(request, f"{n} paiement(s) marqué(s) comme remboursé(s).")


admin.site.register(MemberInvite)
