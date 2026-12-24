from django.urls import reverse
from rest_framework.test import APITestCase

from accounts.models import CustomUser
from notifications.models import Notification


class NotificationAPITests(APITestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email="notification_student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        self.other_user = CustomUser.objects.create_user(
            email="other_student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )

        self.list_url = reverse("notifications:list")
        self.read_all_url = reverse("notifications:mark_all_read")

        self.notification = Notification.objects.create(
            recipient=self.user,
            title="Test notification",
            message="Test message",
        )

        self.client.force_authenticate(user=self.user)

    def create_notification(self, recipient, title="Notification", is_read=False):
        return Notification.objects.create(
            recipient=recipient,
            title=title,
            message="Test message",
            is_read=is_read,
        )

    def test_user_can_list_own_notifications(self):
        own_notification = self.create_notification(self.user, "Own notification")
        self.create_notification(self.other_user, "Other user's notification")

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        returned_ids = [item["id"] for item in response.data["results"]]

        self.assertIn(self.notification.id, returned_ids)
        self.assertIn(own_notification.id, returned_ids)
        self.assertEqual(len(returned_ids), 2)

    def test_unread_count_includes_only_own_unread_notifications(self):
        self.create_notification(self.user, "Read notification", is_read=True)
        self.create_notification(self.user, "Unread notification")
        self.create_notification(self.other_user, "Other unread notification")

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)

    def test_notification_list_is_limited_to_50_results(self):
        for number in range(55):
            self.create_notification(self.user, f"Notification {number}")

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 50)
        self.assertEqual(response.data["count"], 56)

    def test_user_can_mark_own_notification_as_read(self):
        url = reverse(
            "notifications:mark_read",
            kwargs={"pk": self.notification.pk},
        )

        response = self.client.post(url)

        self.assertEqual(response.status_code, 200)
        self.notification.refresh_from_db()
        self.assertTrue(self.notification.is_read)

    def test_user_cannot_mark_another_users_notification_as_read(self):
        other_notification = self.create_notification(self.other_user)
        url = reverse(
            "notifications:mark_read",
            kwargs={"pk": other_notification.pk},
        )

        response = self.client.post(url)

        self.assertEqual(response.status_code, 404)
        other_notification.refresh_from_db()
        self.assertFalse(other_notification.is_read)

    def test_mark_read_returns_404_for_missing_notification(self):
        url = reverse(
            "notifications:mark_read",
            kwargs={"pk": 999999},
        )

        response = self.client.post(url)

        self.assertEqual(response.status_code, 404)

    def test_mark_all_read_only_updates_current_users_notifications(self):
        own_unread = self.create_notification(self.user, "Own unread")
        own_read = self.create_notification(self.user, "Own read", is_read=True)
        other_unread = self.create_notification(self.other_user, "Other unread")

        response = self.client.post(self.read_all_url)

        self.assertEqual(response.status_code, 200)

        own_unread.refresh_from_db()
        own_read.refresh_from_db()
        other_unread.refresh_from_db()

        self.assertTrue(own_unread.is_read)
        self.assertTrue(own_read.is_read)
        self.assertFalse(other_unread.is_read)

    def test_unauthenticated_user_cannot_access_notification_endpoints(self):
        self.client.force_authenticate(user=None)

        read_url = reverse(
            "notifications:mark_read",
            kwargs={"pk": self.notification.pk},
        )

        endpoints = [
            ("get", self.list_url),
            ("post", read_url),
            ("post", self.read_all_url),
        ]

        for method, url in endpoints:
            with self.subTest(method=method, url=url):
                response = getattr(self.client, method)(url)
                self.assertEqual(response.status_code, 401)
