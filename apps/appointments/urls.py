from django.urls import path
from .views import (
    AdminAppointmentsView,
    AdminBookView,
    AdminCancelView,
    AdminOutcomeView,
    AdminRescheduleView,
    AdminSlipView,
    AppointmentCalendarView,
    BookingConfirmationView,
    DoctorAllAppointmentsView,
    DoctorCancelView,
    DoctorNoteView,
    DoctorOutcomeView,
    DoctorPatientHistoryView,
    DoctorTodayView,
    MyAppointmentsView,
    PatientCancelView,
    VisitDetailsView,
)

app_name = "appointments"

urlpatterns = [
    path("book/details/", VisitDetailsView.as_view(), name="visit_details"),
    path("book/confirmed/<str:reference>/", BookingConfirmationView.as_view(), name="confirmation_slip"),
    path("appointments/", MyAppointmentsView.as_view(), name="my_appointments"),
    path("appointments/<str:reference>/cancel/", PatientCancelView.as_view(), name="cancel"),
    path("appointments/<str:reference>/calendar.ics", AppointmentCalendarView.as_view(), name="calendar_ics"),
    path("doctor/today/", DoctorTodayView.as_view(), name="doctor_today"),
    path("doctor/appointments/", DoctorAllAppointmentsView.as_view(), name="doctor_all"),
    path("doctor/appointments/<str:reference>/outcome/", DoctorOutcomeView.as_view(), name="doctor_outcome"),
    path("doctor/appointments/<str:reference>/cancel/", DoctorCancelView.as_view(), name="doctor_cancel"),
    path("doctor/appointments/<str:reference>/note/", DoctorNoteView.as_view(), name="doctor_note"),
    path("doctor/patients/<str:patient_code>/", DoctorPatientHistoryView.as_view(), name="doctor_patient_history"),
    path("admin/appointments/", AdminAppointmentsView.as_view(), name="admin_appointments"),
    path("admin/appointments/<str:reference>/reschedule/", AdminRescheduleView.as_view(), name="admin_reschedule"),
    path("admin/appointments/<str:reference>/cancel/", AdminCancelView.as_view(), name="admin_cancel"),
    path("admin/appointments/<str:reference>/outcome/", AdminOutcomeView.as_view(), name="admin_outcome"),
    path("admin/book/", AdminBookView.as_view(), name="admin_book"),
    path("admin/slip/<str:reference>/", AdminSlipView.as_view(), name="admin_slip"),
]
