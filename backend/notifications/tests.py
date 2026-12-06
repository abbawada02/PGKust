from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from .models import Notification
from .utils import notify


class NotificationAPITests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            email="notification-user@example.com",
            password="test-password",
        )
        self.other_user = user_model.objects.create_user(
            email="notification-other@example.com",
            password="test-password",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.list_url = reverse("notifications:list")
        self.read_all_url = reverse("notifications:mark_all_read")

    def create_notification(self, recipient, **overrides):
        defaults = {
            "notification_type": Notification.NotificationType.GENERAL,
            "title": "Test notification",
            "message": "Test notification message",
            "link": "",
            "is_read": False,
        }
        defaults.update(overrides)
        return Notification.objects.create(recipient=recipient, **defaults)

    def test_list_returns_only_recipient_notifications_and_unread_count(self):
        read_notification = self.create_notification(
            self.user,
            title="Read notification",
            is_read=True,
        )
        unread_notification = self.create_notification(
            self.user,
            notification_type=Notification.NotificationType.FEE,
            title="Unread notification",
            message="Fee payment received",
            link="/student/fees",
        )
        self.create_notification(self.other_user, title="Other user's notification")

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            {item["id"] for item in response.data["results"]},
            {read_notification.pk, unread_notification.pk},
        )
        unread_data = next(
            item for item in response.data["results"]
            if item["id"] == unread_notification.pk
        )
        self.assertEqual(unread_data["notification_type"], Notification.NotificationType.FEE)
        self.assertEqual(unread_data["title"], "Unread notification")
        self.assertEqual(unread_data["message"], "Fee payment received")
        self.assertEqual(unread_data["link"], "/student/fees")
        self.assertFalse(unread_data["is_read"])

    def test_list_orders_notifications_newest_first(self):
        now = timezone.now()
        older = self.create_notification(self.user, title="Older")
        middle = self.create_notification(self.user, title="Middle")
        newest = self.create_notification(self.user, title="Newest")
        Notification.objects.filter(pk=older.pk).update(
            created_at=now - timedelta(minutes=2)
        )
        Notification.objects.filter(pk=middle.pk).update(
            created_at=now - timedelta(minutes=1)
        )
        Notification.objects.filter(pk=newest.pk).update(created_at=now)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["id"] for item in response.data["results"]],
            [newest.pk, middle.pk, older.pk],
        )

    def test_list_is_limited_to_50_newest_notifications(self):
        now = timezone.now()
        notifications = []
        for index in range(55):
            notification = self.create_notification(
                self.user,
                title="Notification {}".format(index),
            )
            Notification.objects.filter(pk=notification.pk).update(
                created_at=now + timedelta(seconds=index)
            )
            notifications.append(notification)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["results"]), 50)
        self.assertEqual(response.data["count"], 55)
        self.assertEqual(
            [item["id"] for item in response.data["results"]],
            [item.pk for item in reversed(notifications[-50:])],
        )

    def test_mark_one_read_and_repeated_read_requests_are_successful(self):
        notification = self.create_notification(self.user)
        url = reverse("notifications:mark_read", args=[notification.pk])

        first_response = self.client.post(url)
        repeated_response = self.client.post(url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(repeated_response.status_code, status.HTTP_200_OK)
        self.assertEqual(first_response.data, {"detail": "Marked as read."})
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

    def test_mark_one_read_returns_not_found_for_missing_or_other_users_notification(self):
        another_users_notification = self.create_notification(self.other_user)
        missing_url = reverse(
            "notifications:mark_read",
            args=[another_users_notification.pk + 1000],
        )
        other_users_url = reverse(
            "notifications:mark_read",
            args=[another_users_notification.pk],
        )

        missing_response = self.client.post(missing_url)
        other_users_response = self.client.post(other_users_url)

        self.assertEqual(missing_response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(other_users_response.status_code, status.HTTP_404_NOT_FOUND)
        for response in (missing_response, other_users_response):
            with self.subTest(response=response):
                self.assertEqual(
                    response.json(),
                    {
                        "success": False,
                        "status_code": status.HTTP_404_NOT_FOUND,
                        "errors": {"detail": "Not found."},
                    },
                )
        another_users_notification.refresh_from_db()
        self.assertFalse(another_users_notification.is_read)

    def test_mark_all_read_is_user_scoped_and_repeatable(self):
        unread = self.create_notification(self.user, title="Unread")
        already_read = self.create_notification(
            self.user,
            title="Already read",
            is_read=True,
        )
        another_users_unread = self.create_notification(self.other_user)

        first_response = self.client.post(self.read_all_url)
        repeated_response = self.client.post(self.read_all_url)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(repeated_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            first_response.data,
            {"detail": "All notifications marked as read."},
        )
        unread.refresh_from_db()
        already_read.refresh_from_db()
        another_users_unread.refresh_from_db()
        self.assertTrue(unread.is_read)
        self.assertTrue(already_read.is_read)
        self.assertFalse(another_users_unread.is_read)

    def test_anonymous_users_cannot_list_or_mark_notifications_read(self):
        notification = self.create_notification(self.user)
        anonymous_client = APIClient()

        responses = (
            anonymous_client.get(self.list_url),
            anonymous_client.post(
                reverse("notifications:mark_read", args=[notification.pk])
            ),
            anonymous_client.post(self.read_all_url),
        )

        for response in responses:
            with self.subTest(status=response.status_code):
                self.assertIn(
                    response.status_code,
                    (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
                )
                error = response.json()
                self.assertEqual(error["success"], False)
                self.assertEqual(error["status_code"], response.status_code)
                self.assertIn("detail", error["errors"])
        notification.refresh_from_db()
        self.assertFalse(notification.is_read)


@override_settings(DEFAULT_FROM_EMAIL="notifications@example.com")
class NotifyUtilityTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="notify-utility@example.com",
            password="test-password",
        )

    @patch("notifications.utils.send_mail", return_value=1)
    def test_notify_creates_notification_and_sends_email(self, send_mail):
        notify(
            recipient=self.user,
            title="Registration approved",
            message="Your registration has been approved.",
            notification_type=Notification.NotificationType.REGISTRATION,
            link="/student/dashboard",
        )

        notification = Notification.objects.get(
            recipient=self.user,
            title="Registration approved",
        )
        self.assertEqual(
            notification.notification_type,
            Notification.NotificationType.REGISTRATION,
        )
        self.assertEqual(
            notification.message,
            "Your registration has been approved.",
        )
        self.assertEqual(notification.link, "/student/dashboard")
        self.assertFalse(notification.is_read)
        send_mail.assert_called_once_with(
            subject="[ADUST CS PGMS] Registration approved",
            message="Your registration has been approved.",
            from_email="notifications@example.com",
            recipient_list=[self.user.email],
            fail_silently=True,
        )

    @patch("notifications.utils.send_mail")
    def test_notify_skips_email_when_disabled(self, send_mail):
        notify(
            recipient=self.user,
            title="In-system notice",
            message="This notification should not send an email.",
            send_email=False,
        )

        notification = Notification.objects.get(
            recipient=self.user,
            title="In-system notice",
        )
        self.assertEqual(
            notification.message,
            "This notification should not send an email.",
        )
        send_mail.assert_not_called()

    @patch(
        "notifications.utils.send_mail",
        side_effect=OSError("Email service unavailable"),
    )
    def test_notify_keeps_database_notification_when_email_sending_fails(self, send_mail):
        notify(
            recipient=self.user,
            title="Fee payment confirmed",
            message="Your fee payment was confirmed.",
        )

        notification = Notification.objects.get(
            recipient=self.user,
            title="Fee payment confirmed",
        )
        self.assertEqual(notification.message, "Your fee payment was confirmed.")
        send_mail.assert_called_once()
