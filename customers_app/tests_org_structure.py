# -*- coding: utf-8 -*-
"""Автотесты модернизации оргструктуры: косвенные связи с подписями, фильтр Division и права."""

import datetime
import json

from django.test import Client, TestCase
from django.urls import reverse

from customers_app.models import (
    DataBaseUser,
    Division,
    OrgStructure,
    OrgStructureIndirectLink,
    OrgStructureNode,
)
from customers_app.services.org_structure_service import OrgStructureService


class OrgStructureIndirectLinksTests(TestCase):
    def setUp(self):
        self.admin = DataBaseUser.objects.create_superuser(
            username="org_admin", password="pw-12345", email="admin@barkol.ru",
            first_name="Админ", last_name="Тестов",
        )
        self.viewer = DataBaseUser.objects.create_user(
            username="org_viewer", password="pw-12345", email="viewer@barkol.ru",
            first_name="Зритель", last_name="Тестов",
        )
        self.div_active = Division.objects.create(name="Отдел ИТ", code="01", active=True)
        self.div_inactive = Division.objects.create(name="Старый отдел", code="02", active=False)

        self.structure = OrgStructure.objects.create(
            title="Схема тест",
            version_code="2026-T",
            start_date=datetime.date(2026, 1, 1),
            is_active=True,
        )
        self.root = OrgStructureNode.objects.create(
            structure=self.structure, custom_name="Гендиректор", level=0, node_type="TOP_MANAGEMENT"
        )
        self.sec_it = OrgStructureNode.objects.create(
            structure=self.structure, custom_name="Зам. по ИТ", parent=self.root, level=1
        )
        self.sec_ib = OrgStructureNode.objects.create(
            structure=self.structure, custom_name="Зам. по ИБ", parent=self.root, level=1
        )
        self.child = OrgStructureNode.objects.create(
            structure=self.structure,
            division=self.div_active,
            custom_name="ИА отдел",
            parent=self.sec_it,
            level=2,
        )

    def test_service_syncs_indirect_links_and_blocks_invalid(self):
        OrgStructureService.create_or_update_node(
            self.structure.id,
            {
                "id": self.child.id,
                "parent_id": self.sec_it.id,
                "indirect_parents": [
                    {"parent_id": self.sec_ib.id, "label": "по вопросам ИБ"},
                    {"parent_id": self.root.id, "label": "прямая отчётность"},
                    {"parent_id": self.child.id, "label": "самоподчинение"},
                    {"parent_id": self.sec_it.id, "label": "дубль прямого"},
                ],
            },
        )
        links = list(OrgStructureIndirectLink.objects.filter(child_node=self.child).order_by("parent_node_id"))
        self.assertEqual(len(links), 2)
        labels_by_parent = {lnk.parent_node_id: lnk.label for lnk in links}
        self.assertEqual(labels_by_parent[self.sec_ib.id], "по вопросам ИБ")
        self.assertEqual(labels_by_parent[self.root.id], "прямая отчётность")

    def test_data_api_returns_indirect_links_and_division_active(self):
        OrgStructureIndirectLink.objects.create(
            parent_node=self.sec_ib, child_node=self.child, label="контроль ИБ"
        )
        client = Client()
        client.force_login(self.viewer)
        resp = client.get(reverse("customers_app:api_org_structure_data"), {"structure_id": self.structure.id})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["indirect_links"]), 1)
        self.assertEqual(data["indirect_links"][0]["label"], "контроль ИБ")
        div_active_map = {d["id"]: d["active"] for d in data["divisions"]}
        self.assertTrue(div_active_map[self.div_active.id])
        self.assertFalse(div_active_map[self.div_inactive.id])

    def test_node_save_api_and_version_copy_preserve_indirect_links(self):
        client = Client()
        client.force_login(self.admin)
        resp = client.post(
            reverse("customers_app:api_org_structure_node_save"),
            data=json.dumps({
                "structure_id": self.structure.id,
                "node_data": {
                    "id": self.child.id,
                    "parent_id": self.sec_it.id,
                    "indirect_parents": [{"parent_id": self.sec_ib.id, "label": "по вопросам безопасности"}],
                },
            }),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        node_json = resp.json()["node"]
        self.assertEqual(len(node_json["indirect_parents"]), 1)
        self.assertEqual(node_json["indirect_parents"][0]["label"], "по вопросам безопасности")

        resp_ver = client.post(
            reverse("customers_app:api_org_structure_create_version"),
            data=json.dumps({
                "title": "Новая редакция",
                "version_code": "2026-T2",
                "start_date": "2026-12-30",
                "copy_from_id": self.structure.id,
            }),
            content_type="application/json",
        )
        self.assertEqual(resp_ver.status_code, 200)
        new_sid = resp_ver.json()["structure"]["id"]
        copied_links = OrgStructureIndirectLink.objects.filter(child_node__structure_id=new_sid)
        self.assertEqual(copied_links.count(), 1)
        self.assertEqual(copied_links.first().label, "по вопросам безопасности")

    def test_palette_hidden_for_readonly_viewer(self):
        client = Client()
        client.force_login(self.viewer)
        resp = client.get(reverse("customers_app:org_structure_builder"))
        self.assertEqual(resp.status_code, 200)
        html_str = resp.content.decode("utf-8")
        self.assertNotIn('id="orgPaletteSidebar"', html_str)
        self.assertIn('id="btnToggleIndirect"', html_str)
        self.assertIn('id="btnFitScreen"', html_str)

        client.force_login(self.admin)
        resp_admin = client.get(reverse("customers_app:org_structure_builder"))
        self.assertEqual(resp_admin.status_code, 200)
        admin_html = resp_admin.content.decode("utf-8")
        self.assertIn('id="orgPaletteSidebar"', admin_html)
        self.assertIn('id="paletteShowInactive"', admin_html)
        self.assertIn('id="deleteNodeConfirmModal"', admin_html)
