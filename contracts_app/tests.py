import datetime
import os
import tempfile

from django.test import TestCase, override_settings
from django.urls import reverse

from administration_app.models import PortalProperty
from contracts_app.models import Contract, ContractUserAccess, TypeContract, TypeDocuments
from contracts_app.services.access import ContractAccessService
from customers_app.models import AccessLevel, Counteragent, DataBaseUser, Division


class ContractAccessSystemTests(TestCase):
    """Тесты персональной матрицы доступа, автоподстановки уровня по типу и вьюх /contracts/."""

    @classmethod
    def setUpTestData(cls):
        PortalProperty.objects.create(portal_name='БАРКОЛ', portal_paginator=10)

        cls.lvl_full = AccessLevel.objects.create(level=1, name='Полный доступ')
        cls.lvl_limited = AccessLevel.objects.create(level=3, name='Ограниченный доступ')
        cls.lvl_public = AccessLevel.objects.create(level=4, name='Общий доступ')

        cls.doc_type = TypeDocuments.objects.create(type_document='Договор')
        cls.division = Division.objects.create(code='DIV1', name='Отдел 1', active=True)

        cls.type_common = TypeContract.objects.create(
            type_contract='Прочее', default_access=cls.lvl_public
        )
        cls.type_insurance = TypeContract.objects.create(
            type_contract='Страхование', default_access=cls.lvl_full
        )
        cls.type_main_income = TypeContract.objects.create(
            type_contract='Доходы осн', default_access=cls.lvl_limited
        )

        cls.ca_alpha = Counteragent.objects.create(short_name='ООО Альфа', full_name='Альфа', inn='7701000001')
        cls.ca_beta = Counteragent.objects.create(short_name='ООО Бета', full_name='Бета', inn='7702000002')
        cls.ca_secret = Counteragent.objects.create(short_name='ООО Секрет', full_name='Секрет', inn='7703000003')

        cls.superuser = DataBaseUser.objects.create_superuser(
            username='su_contracts', password='x', last_name='Супер', first_name='Админ'
        )
        cls.user_no_access = DataBaseUser.objects.create_user(
            username='no_acc', password='x', last_name='Без', first_name='Права'
        )
        cls.user_lawyer = DataBaseUser.objects.create_user(
            username='lawyer', password='x', last_name='Юрист', first_name='Иван'
        )
        cls.user_limited_no_main = DataBaseUser.objects.create_user(
            username='limited_nomain', password='x', last_name='Огр', first_name='Петр'
        )
        cls.user_insurance = DataBaseUser.objects.create_user(
            username='ins_spec', password='x', last_name='Страх', first_name='Анна'
        )
        cls.user_only_ca_or_type = DataBaseUser.objects.create_user(
            username='only_sel', password='x', last_name='Точечный', first_name='Олег'
        )

        # Профили доступа
        ContractUserAccess.objects.create(
            user=cls.user_lawyer,
            access_scope=ContractUserAccess.SCOPE_ALL,
            can_view=True,
            can_add=True,
            can_edit=True,
            can_delete=True,
            can_view_unpublished=True,
            can_report=True,
        )

        lim_prof = ContractUserAccess.objects.create(
            user=cls.user_limited_no_main,
            access_scope=ContractUserAccess.SCOPE_BY_LEVEL,
            max_access_level=cls.lvl_limited,
            can_view=True,
            can_edit=True,
            can_delete=False,
        )
        lim_prof.denied_types.add(cls.type_main_income)

        ins_prof = ContractUserAccess.objects.create(
            user=cls.user_insurance,
            access_scope=ContractUserAccess.SCOPE_BY_LEVEL,
            max_access_level=cls.lvl_public,
            can_view=True,
        )
        ins_prof.allowed_types.add(cls.type_insurance)

        sel_prof = ContractUserAccess.objects.create(
            user=cls.user_only_ca_or_type,
            access_scope=ContractUserAccess.SCOPE_ONLY_SELECTED,
            can_view=True,
            can_report=True,
        )
        sel_prof.allowed_types.add(cls.type_insurance)
        sel_prof.allowed_counteragents.add(cls.ca_beta)
        sel_prof.denied_counteragents.add(cls.ca_secret)

        # Договоры
        cls.c_public = Contract.objects.create(
            contract_counteragent=cls.ca_alpha,
            contract_number='PUB-1',
            date_conclusion=datetime.date(2026, 2, 1),
            subject_contract='Общий договор',
            type_of_contract=cls.type_common,
            type_of_document=cls.doc_type,
            access=cls.lvl_public,
            allowed_placed=True,
        )
        cls.c_limited = Contract.objects.create(
            contract_counteragent=cls.ca_beta,
            contract_number='LIM-1',
            date_conclusion=datetime.date(2026, 2, 2),
            subject_contract='Ограниченный Бета',
            type_of_contract=cls.type_common,
            type_of_document=cls.doc_type,
            access=cls.lvl_limited,
            allowed_placed=True,
        )
        cls.c_main_income = Contract.objects.create(
            contract_counteragent=cls.ca_alpha,
            contract_number='MAIN-1',
            date_conclusion=datetime.date(2026, 2, 3),
            subject_contract='Основная деятельность',
            type_of_contract=cls.type_main_income,
            type_of_document=cls.doc_type,
            access=cls.lvl_limited,
            allowed_placed=True,
        )
        cls.c_insurance_full = Contract.objects.create(
            contract_counteragent=cls.ca_alpha,
            contract_number='INS-1',
            date_conclusion=datetime.date(2026, 2, 4),
            subject_contract='Страхование ВС',
            type_of_contract=cls.type_insurance,
            type_of_document=cls.doc_type,
            access=cls.lvl_full,
            allowed_placed=True,
        )
        cls.c_ins_secret = Contract.objects.create(
            contract_counteragent=cls.ca_secret,
            contract_number='INS-SEC',
            date_conclusion=datetime.date(2026, 2, 5),
            subject_contract='Секретное страхование',
            type_of_contract=cls.type_insurance,
            type_of_document=cls.doc_type,
            access=cls.lvl_full,
            allowed_placed=True,
        )
        cls.c_unpublished = Contract.objects.create(
            contract_counteragent=cls.ca_alpha,
            contract_number='DRAFT-1',
            date_conclusion=datetime.date(2026, 2, 6),
            subject_contract='Черновик',
            type_of_contract=cls.type_common,
            type_of_document=cls.doc_type,
            access=cls.lvl_public,
            allowed_placed=False,
        )

    def test_no_profile_denied_everywhere(self):
        self.assertFalse(ContractAccessService.can_view_contracts(self.user_no_access))
        self.assertEqual(ContractAccessService.filter_queryset(Contract.objects.all(), self.user_no_access).count(), 0)

        self.client.force_login(self.user_no_access)
        self.assertEqual(self.client.get(reverse('contracts_app:index')).status_code, 403)
        self.assertEqual(self.client.get(reverse('contracts_app:detail', args=[self.c_public.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('contracts_app:search')).status_code, 403)
        self.assertEqual(self.client.get(reverse('contracts_app:contract_report')).status_code, 403)

    def test_limited_with_denied_type_and_edit_delete_flags(self):
        qs = ContractAccessService.filter_queryset(Contract.objects.all(), self.user_limited_no_main)
        pks = set(qs.values_list('pk', flat=True))
        # Видит c_public и c_limited; не видит c_main_income (запрещён тип), c_insurance_full (уровень 1), c_unpublished
        self.assertEqual(pks, {self.c_public.pk, self.c_limited.pk})

        self.assertTrue(ContractAccessService.can_edit_contract(self.user_limited_no_main, self.c_public))
        self.assertFalse(ContractAccessService.can_delete_contract(self.user_limited_no_main, self.c_public))

        self.client.force_login(self.user_limited_no_main)
        self.assertEqual(self.client.get(reverse('contracts_app:detail', args=[self.c_main_income.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('contracts_app:update', args=[self.c_public.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('contracts_app:delete', args=[self.c_public.pk])).status_code, 403)

    def test_insurance_extension_over_public_level(self):
        qs = ContractAccessService.filter_queryset(Contract.objects.all(), self.user_insurance)
        pks = set(qs.values_list('pk', flat=True))
        self.assertEqual(pks, {self.c_public.pk, self.c_insurance_full.pk, self.c_ins_secret.pk})

    def test_only_selected_or_logic_and_counteragent_deny(self):
        qs = ContractAccessService.filter_queryset(Contract.objects.all(), self.user_only_ca_or_type)
        pks = set(qs.values_list('pk', flat=True))
        # Видит: c_limited (контрагент Бета, хотя уровень Ограниченный) И c_insurance_full (тип Страхование, хотя уровень Полный)
        # НЕ видит: c_public (Прочее/Альфа), c_ins_secret (запрещённый контрагент Секрет)
        self.assertEqual(pks, {self.c_limited.pk, self.c_insurance_full.pk})

    def test_lawyer_scope_all_and_explicit_delete(self):
        qs = ContractAccessService.filter_queryset(Contract.objects.all(), self.user_lawyer)
        self.assertEqual(qs.count(), Contract.objects.count())
        self.assertTrue(ContractAccessService.can_delete_contract(self.user_lawyer, self.c_public))

        self.client.force_login(self.user_lawyer)
        self.assertEqual(self.client.get(reverse('contracts_app:detail', args=[self.c_unpublished.pk])).status_code, 200)
        # Не суперпользователь не может открыть настройки доступа /contracts/access/
        self.assertEqual(self.client.get(reverse('contracts_app:access_list')).status_code, 403)

    def test_contract_create_autofills_access_from_type(self):
        self.client.force_login(self.user_lawyer)
        resp = self.client.post(
            reverse('contracts_app:create'),
            data={
                'contract_counteragent': self.ca_alpha.pk,
                'contract_number': 'AUTO-INS-1',
                'date_conclusion': '2026-03-01',
                'type_of_contract': self.type_insurance.pk,
                'type_of_document': self.doc_type.pk,
                'divisions': [self.division.pk],
                'subject_contract': 'Автоуровень из типа Страхование',
                'allowed_placed': 'on',
            },
        )
        self.assertEqual(resp.status_code, 302)
        created = Contract.objects.get(contract_number='AUTO-INS-1')
        self.assertEqual(created.access_id, self.lvl_full.pk)

    def test_access_settings_ui_superuser_only_and_bulk_type_save(self):
        self.client.force_login(self.superuser)
        resp_list = self.client.get(reverse('contracts_app:access_list'))
        self.assertEqual(resp_list.status_code, 200)
        self.assertContains(resp_list, 'Настройка доступа к договорам')

        resp_add = self.client.get(reverse('contracts_app:access_add'))
        self.assertEqual(resp_add.status_code, 200)

        resp_create = self.client.post(
            reverse('contracts_app:access_add'),
            data={
                'user': self.user_no_access.pk,
                'is_active': 'on',
                'access_scope': ContractUserAccess.SCOPE_ONLY_SELECTED,
                'allowed_counteragents': [self.ca_alpha.pk],
                'can_view': 'on',
                'comment': 'Только Альфа',
            },
            follow=True,
        )
        self.assertEqual(resp_create.status_code, 200)
        ContractAccessService.clear_cache(self.user_no_access)
        self.assertTrue(ContractAccessService.can_view_contracts(self.user_no_access))

        # Массовое сохранение уровня по умолчанию и применение к существующим договорам
        resp_types = self.client.post(
            reverse('contracts_app:access_types_save'),
            data={
                f'type_access_{self.type_common.pk}': str(self.lvl_limited.pk),
                f'type_access_{self.type_insurance.pk}': str(self.lvl_full.pk),
                f'type_access_{self.type_main_income.pk}': str(self.lvl_limited.pk),
            },
        )
        self.assertEqual(resp_types.status_code, 302)
        self.type_common.refresh_from_db()
        self.assertEqual(self.type_common.default_access_id, self.lvl_limited.pk)

        resp_sync = self.client.post(reverse('contracts_app:access_type_sync', args=[self.type_common.pk]))
        self.assertEqual(resp_sync.status_code, 302)
        self.c_public.refresh_from_db()
        self.assertEqual(self.c_public.access_id, self.lvl_limited.pk)

    def test_counteragent_check_requires_login(self):
        resp_anon = self.client.get(reverse('contracts_app:counteragent_check'))
        self.assertEqual(resp_anon.status_code, 302)

        self.client.force_login(self.user_lawyer)
        resp_ok = self.client.get(reverse('contracts_app:counteragent_check'))
        self.assertEqual(resp_ok.status_code, 200)

    def test_parent_access_change_cascades_to_children(self):
        child = Contract.objects.create(
            parent_category=self.c_public,
            contract_counteragent=self.ca_alpha,
            contract_number='SUPP-1',
            date_conclusion=datetime.date(2026, 2, 10),
            subject_contract='Доп. соглашение',
            type_of_contract=self.type_common,
            type_of_document=self.doc_type,
            access=self.lvl_public,
            allowed_placed=True,
        )
        self.client.force_login(self.user_lawyer)
        resp = self.client.post(
            reverse('contracts_app:update', args=[self.c_public.pk]),
            data={
                'contract_counteragent': self.c_public.contract_counteragent_id,
                'type_of_contract': self.c_public.type_of_contract_id,
                'contract_number': self.c_public.contract_number,
                'date_conclusion': '2026-02-01',
                'divisions': [self.division.pk],
                'type_of_document': self.c_public.type_of_document_id,
                'access': self.lvl_full.pk,
                'subject_contract': self.c_public.subject_contract,
                'allowed_placed': 'on',
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.c_public.refresh_from_db()
        child.refresh_from_db()
        self.assertEqual(self.c_public.access_id, self.lvl_full.pk)
        self.assertEqual(child.access_id, self.lvl_full.pk)


class ProtectedMediaTests(TestCase):
    """Тесты защиты /media/ (аутентификация + права на файлы договоров + X-Accel-Redirect)."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)

        self.lvl_full = AccessLevel.objects.create(level=1, name='Полный доступ')
        self.lvl_public = AccessLevel.objects.create(level=5, name='Общий доступ')
        self.type_common = TypeContract.objects.create(type_contract='Прочее', default_access=self.lvl_public)
        self.doc_type = TypeDocuments.objects.create(type_document='Договор', short_name='ДОГ', file_name_prefix='DOG')
        self.ca = Counteragent.objects.create(short_name='ООО Тест', full_name='ООО Тест', inn='7700000001')

        self.user_no_access = DataBaseUser.objects.create_user(
            username='media_noacc',
            password='pw',
            first_name='Без',
            last_name='Доступа',
            user_access=self.lvl_public,
        )
        self.user_allowed = DataBaseUser.objects.create_user(
            username='media_allowed',
            password='pw',
            first_name='С',
            last_name='Доступом',
            user_access=self.lvl_full,
        )
        ContractUserAccess.objects.create(
            user=self.user_allowed,
            is_active=True,
            access_scope=ContractUserAccess.SCOPE_BY_LEVEL,
            max_access_level=self.lvl_full,
            can_view=True,
        )

        # Создаём тестовый файл договора и обычный файл в MEDIA_ROOT
        contracts_dir = os.path.join(self.tmp_dir.name, 'contracts', '7700000001')
        os.makedirs(contracts_dir, exist_ok=True)
        self.contract_rel = 'contracts/7700000001/secret_договор.pdf'
        with open(os.path.join(self.tmp_dir.name, 'contracts', '7700000001', 'secret_договор.pdf'), 'wb') as f:
            f.write(b'%PDF-1.4 test')

        other_dir = os.path.join(self.tmp_dir.name, 'hr')
        os.makedirs(other_dir, exist_ok=True)
        self.other_rel = 'hr/doc.txt'
        with open(os.path.join(other_dir, 'doc.txt'), 'wb') as f:
            f.write(b'hello')

        self.contract = Contract.objects.create(
            contract_counteragent=self.ca,
            contract_number='SEC-1',
            date_conclusion=datetime.date(2026, 3, 1),
            subject_contract='Секретный договор',
            type_of_contract=self.type_common,
            type_of_document=self.doc_type,
            access=self.lvl_full,
            allowed_placed=True,
            doc_file=self.contract_rel,
        )

    def test_anonymous_blocked_for_all_media(self):
        with override_settings(MEDIA_ROOT=self.tmp_dir.name):
            r_pdf = self.client.get(f'/media/{self.contract_rel}')
            self.assertEqual(r_pdf.status_code, 403)

            r_nav = self.client.get(f'/media/{self.contract_rel}', HTTP_ACCEPT='text/html')
            self.assertEqual(r_nav.status_code, 302)

            r_other = self.client.get(f'/media/{self.other_rel}')
            self.assertEqual(r_other.status_code, 403)

    def test_authenticated_user_without_contract_access_gets_403(self):
        with override_settings(MEDIA_ROOT=self.tmp_dir.name):
            self.client.force_login(self.user_no_access)
            r_pdf = self.client.get(f'/media/{self.contract_rel}')
            self.assertEqual(r_pdf.status_code, 403)

            # Обычные файлы в /media/ доступны авторизованному пользователю
            r_other = self.client.get(f'/media/{self.other_rel}')
            self.assertEqual(r_other.status_code, 200)
            r_other.close()

    def test_allowed_user_gets_file_or_x_accel_redirect(self):
        with override_settings(MEDIA_ROOT=self.tmp_dir.name, USE_X_ACCEL_REDIRECT=True):
            self.client.force_login(self.user_allowed)
            resp = self.client.get(f'/media/{self.contract_rel}')
            self.assertEqual(resp.status_code, 200)
            self.assertIn('X-Accel-Redirect', resp.headers)
            self.assertTrue(resp.headers['X-Accel-Redirect'].startswith('/protected_media/contracts/7700000001/'))
            self.assertEqual(resp.headers.get('Cache-Control'), 'private, no-store')
            self.assertEqual(resp.headers.get('X-Content-Type-Options'), 'nosniff')

        with override_settings(MEDIA_ROOT=self.tmp_dir.name, USE_X_ACCEL_REDIRECT=False):
            self.client.force_login(self.user_allowed)
            resp_local = self.client.get(f'/media/{self.contract_rel}')
            self.assertEqual(resp_local.status_code, 200)
            resp_local.close()

    def test_path_traversal_blocked(self):
        with override_settings(MEDIA_ROOT=self.tmp_dir.name):
            self.client.force_login(self.user_allowed)
            resp = self.client.get('/media/contracts/../../settings.py')
            self.assertIn(resp.status_code, (403, 404))
