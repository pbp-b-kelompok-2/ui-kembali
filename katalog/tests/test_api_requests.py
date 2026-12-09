from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from katalog.models import Item, ItemRequest
from katalog.tests.test_api import make_item

User = get_user_model()


class RequestDecisionAPITest(APITestCase):
    """The mobile request flow: accept, reject, cancel, and complete.

    Status rules match the website views (katalog/views.py):
    PENDING -> DITERIMA -> SELESAI, or DITOLAK / DIBATALKAN.
    """

    def setUp(self):
        self.owner = User.objects.create_user(username="owner", password="test-password")
        self.buyer = User.objects.create_user(username="buyer", password="test-password")
        self.other = User.objects.create_user(username="other", password="test-password")
        self.item = make_item(self.owner)
        self.request = ItemRequest.objects.create(item=self.item, requester=self.buyer)
        self.other_request = ItemRequest.objects.create(item=self.item, requester=self.other)

    def url(self, action, item_request=None):
        item_request = item_request or self.request
        return reverse(f"api:transaction-{action}", args=[item_request.id])

    def refresh(self):
        self.item.refresh_from_db()
        self.request.refresh_from_db()
        self.other_request.refresh_from_db()

    # --- terima / tolak (owner) ----------------------------------------------

    def test_accept_rejects_other_requests_and_books_the_item(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(self.url("accept"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "DITERIMA")
        self.refresh()
        self.assertEqual(self.request.status, ItemRequest.Status.DITERIMA)
        self.assertEqual(self.other_request.status, ItemRequest.Status.DITOLAK)
        self.assertEqual(self.item.status, Item.Status.DIPESAN)

    def test_reject_keeps_the_item_available(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(self.url("reject"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.refresh()
        self.assertEqual(self.request.status, ItemRequest.Status.DITOLAK)
        self.assertEqual(self.other_request.status, ItemRequest.Status.PENDING)
        self.assertEqual(self.item.status, Item.Status.TERSEDIA)

    # --- batal (requester) -----------------------------------------------------

    def test_requester_can_cancel_a_waiting_request(self):
        self.client.force_authenticate(user=self.buyer)

        response = self.client.post(self.url("cancel"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "DIBATALKAN")
        self.assertEqual(response.data["role"], "requester")
        self.refresh()
        self.assertEqual(self.request.status, ItemRequest.Status.DIBATALKAN)
        self.assertEqual(self.item.status, Item.Status.TERSEDIA)

    def test_cancelling_an_accepted_request_frees_the_item(self):
        self.client.force_authenticate(user=self.owner)
        self.client.post(self.url("accept"))
        self.client.force_authenticate(user=self.buyer)

        response = self.client.post(self.url("cancel"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.refresh()
        self.assertEqual(self.request.status, ItemRequest.Status.DIBATALKAN)
        self.assertEqual(self.item.status, Item.Status.TERSEDIA)

    def test_only_the_requester_can_cancel(self):
        for user in (self.owner, self.other):
            self.client.force_authenticate(user=user)
            response = self.client.post(self.url("cancel"))
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.refresh()
        self.assertEqual(self.request.status, ItemRequest.Status.PENDING)

    # --- selesai (owner) ---------------------------------------------------------

    def test_owner_completes_an_accepted_request(self):
        self.client.force_authenticate(user=self.owner)
        self.client.post(self.url("accept"))

        response = self.client.post(self.url("complete"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "SELESAI")
        self.refresh()
        self.assertEqual(self.request.status, ItemRequest.Status.SELESAI)
        self.assertEqual(self.item.status, Item.Status.SELESAI)

    def test_cannot_complete_a_request_that_was_not_accepted(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(self.url("complete"))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.refresh()
        self.assertEqual(self.request.status, ItemRequest.Status.PENDING)

    def test_only_the_owner_can_complete(self):
        self.client.force_authenticate(user=self.owner)
        self.client.post(self.url("accept"))
        self.client.force_authenticate(user=self.buyer)

        response = self.client.post(self.url("complete"))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.refresh()
        self.assertEqual(self.request.status, ItemRequest.Status.DITERIMA)

    def test_finished_requests_cannot_change_again(self):
        self.client.force_authenticate(user=self.owner)
        self.client.post(self.url("accept"))
        self.client.post(self.url("complete"))
        self.client.force_authenticate(user=self.buyer)

        response = self.client.post(self.url("cancel"))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.refresh()
        self.assertEqual(self.request.status, ItemRequest.Status.SELESAI)

    # --- autentikasi ---------------------------------------------------------------

    def test_guests_are_rejected(self):
        for action in ("accept", "reject", "cancel", "complete"):
            response = self.client.post(self.url(action))
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_mobile_token_is_accepted(self):
        token = Token.objects.create(user=self.buyer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

        response = self.client.post(self.url("cancel"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_wrong_method(self):
        self.client.force_authenticate(user=self.buyer)
        response = self.client.get(self.url("cancel"))
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
