"""메뉴 도구 안내가 원본의 다른 행이나 잘못된 번호와 연결되지 않게 한다."""
import copy
import unittest

from v1_build import validate_tool_guide, find_section


class SectionIdentityTests(unittest.TestCase):
    def test_duplicate_section_numbers_require_the_exact_number_and_title(self):
        definitions = dict(no='3', title='용어 정의')
        spaces = dict(no='3', title='매장 공간 구성')
        doc = dict(id='fixture', sections=[definitions, spaces])
        self.assertIs(find_section(doc, '3 매장 공간 구성'), spaces)
        self.assertIs(find_section(doc, '3 용어 정의'), definitions)
        with self.assertRaises(KeyError):
            find_section(doc, '3')
        with self.assertRaises(KeyError):
            find_section(doc, '3 없는 제목')


class ToolGuideTests(unittest.TestCase):
    def setUp(self):
        self.docs = {'fixture': {'id': 'fixture', 'sections': [dict(no='5.1.1', title='도구', tables=[dict(
            header=['메뉴', '번호', '도구'], rows=[['다른 메뉴', '1', '냄비'], ['확인 메뉴', '2, 3', '거름망, 스푼']])])]}}
        self.guide = dict(menu='확인 메뉴', numbers=[2, 3], names=['거름망', '스푼'], cite=['fixture', '5.1.1', 't1:r2'])

    def test_correct_menu_row_is_accepted(self):
        validate_tool_guide(self.guide, self.docs)

    def test_wrong_menu_row_or_tool_number_is_rejected(self):
        for change in [dict(cite=['fixture', '5.1.1', 't1:r1']), dict(numbers=[2, 4]), dict(menu='다른 메뉴')]:
            guide = copy.deepcopy(self.guide); guide.update(change)
            with self.assertRaisesRegex(ValueError, '원본 표'):
                validate_tool_guide(guide, self.docs)

    def test_number_and_name_count_must_match(self):
        guide = dict(self.guide, names=['거름망'])
        with self.assertRaisesRegex(ValueError, '이름 수'):
            validate_tool_guide(guide, self.docs)

    def test_user_confirmed_no_tools_has_no_source_row_claim(self):
        validate_tool_guide(dict(menu='도구 없는 메뉴', numbers=[], names=[]), {})

    def test_grouped_source_requires_each_menu_and_its_original_numbers_and_names(self):
        rows = [['베이스', '④ · ⑧ · ⑩', '소도구·계량 저그·저울(계량·혼합)'],
                ['오트폼', '④ · ⑧ · ⑩', '소도구·계량 저그·저울(계량·혼합)']]
        docs = copy.deepcopy(self.docs)
        table = docs['fixture']['sections'][0]['tables'][0]
        table.update(header=['메뉴', '사용 도구 번호', '사용 도구 및 용도'], rows=rows)
        guide = dict(sourceFormat='grouped', menu=['베이스', '오트폼'], numbers=[4, 8, 10],
                     names=['소도구', '계량 저그', '저울'], cite=['fixture', '5.1.1', 't1:r1-2'])
        validate_tool_guide(guide, docs)
        for change in [dict(menu=['베이스']), dict(numbers=[4, 8, 5]), dict(names=['소도구', '계량 저그', '냄비'])]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, '원본 표'):
                validate_tool_guide(dict(guide, **change), docs)
        # 두 메뉴가 같은 도구를 쓴다고 해도 원본의 두 번째 행을 생략하거나 바꾸지 않는다.
        table['rows'][1][1] = '④ · ⑧ · ⑤'
        with self.assertRaisesRegex(ValueError, '원본 표'):
            validate_tool_guide(guide, docs)


if __name__ == '__main__':
    unittest.main()
