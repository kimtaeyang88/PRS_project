from unittest import TestCase

from pydantic import BaseModel, ValidationError

from shared.company_code import CompanyCode, is_company_code


class Model(BaseModel):
    code: CompanyCode


class IsCompanyCodeTest(TestCase):
    def test_영문_대문자_2자리만_맞다(self):
        for value in ("AA", "AB", "ZZ", "AZ"):
            with self.subTest(value=value):
                self.assertTrue(is_company_code(value))

    def test_규칙에_맞지_않는_값은_거른다(self):
        for value in (
            "aa",
            "Aa",
            "A",
            "ABC",
            "A1",
            "11",
            "CO1",
            "",
            "A ",
            "AA\n",
            "가나",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_company_code(value))

    def test_문자열이_아니면_거른다(self):
        for value in (None, 1, 12, b"AA", ["AA"]):
            with self.subTest(value=value):
                self.assertFalse(is_company_code(value))


class CompanyCodeTypeTest(TestCase):
    def test_타입과_검사_함수는_같은_값을_받아들인다(self):
        for value in ("AA", "ZZ", "aa", "ABC", "A1", "AA\n", ""):
            with self.subTest(value=value):
                try:
                    Model(code=value)
                    accepted = True
                except ValidationError:
                    accepted = False
                self.assertEqual(accepted, is_company_code(value))
