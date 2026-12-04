"""Employee education records, isolated from ERP state and canonical documents.

Uses the existing metadata transaction/Cloud adapter. No account, schema, policy,
mail, scheduler, or document modifications. Every write rechecks current identity.
"""
import base64
import binascii
import re
import html
import zipfile
import io
from html.parser import HTMLParser
import calendar
import copy
import os
import hashlib
import threading
import json
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import lms_store as projects
import content_edit

ROOT = 2026100201
FORMAT = 'momos-education-v1'
COURSE = json.loads(Path(__file__).with_name('onboarding_course.json').read_text(encoding='utf-8'))
STEPS = {s['id']: dict(s, unit=u['id'], plan=s.get('defaultDays', u['plan'])) for u in COURSE['units'] for s in u['steps']}
# v1 교육안(v1_lessons.json)이 원본 문서 기준으로 다시 쓴 항목은 제목·수행 확인 문구를 그쪽으로 맞춘다.
# 기록의 체크 배열 길이는 fit()이 맞추므로, 문구가 바뀐 항목의 이전 체크는 앞에서부터 이어진다.
_LESSONS = Path(__file__).with_name('v1_lessons.json')
# 2026-10-29: '수행 확인'을 없애고 교육 내용(keyPoints) 항목마다 체크한다. 교육 내용이 없는 항목(첫날 OJT 17항목)만 기존 체크 목록.
CHECK_BASIS = 'trainer-2026-10-30'  # 10/30: 체크·완료는 관리자(LMS관리자)만. 교육생 체크는 쓰지 않는다
# 교육 내용 삭제·삽입·분리 시 체크를 한 번만 옮긴다. None은 새 칸이다.
# {교육 id: (표시, 예전 항목 수, 새 순서대로 예전 번호[, 이전 기록 보존·재확인 정책])}
KP_MOVES = {
    'marine-op2-restock': ('kp-2026-11-30-marine-op2-restock', 3, [None, 1, 2], {
        'checkBasis': CHECK_BASIS, 'markNew': True,
        'checkMetadata': ['teacherBranch'], 'completionMetadata': ['completedBranch'],
        'previousTitle': 'OP2 원두·재료·리테일 상품 보충',
        'previousChecks': ['원두와 음료 베이스 재료의 보충 기준을 확인한다.',
                           '리테일 상품과 포장 자재를 기준표에 맞춰 보충한다.',
                           '재고가 부족하면 원본의 요청·공유 절차를 따른다.'],
    }),
    'marine-open-leave': ('kp-2026-11-30-marine-open-leave', 5, [None, 1, None, None, None], {
        'checkBasis': CHECK_BASIS, 'markNew': True,
        'checkMetadata': ['teacherBranch'], 'completionMetadata': ['completedBranch'],
        'previousTitle': 'OP2 퇴근 전 점검·보충·인계',
        'previousChecks': [
            'OP2는 식사 복귀 후(11:00 이후) 퇴근 준비를 시작해 15:00 퇴근 전까지 보충을 마치고, OP1이 최종 확인한다. 수요일은 장보기 발주를 함께 한다.',
            '사전 전체 점검 → 원두·음료 베이스 보충 → 판매 상품 보충 → 유제품·추가 소진 품목 최종 보충 → 택배 정리·공유 순서로 움직인다.',
            '보충은 OP2가 단독으로 하고, 다른 근무자는 필요한 물품의 수량과 위치를 OP2에게 전달한다. 바 내부 재고를 기준과 비교해 필요한 품목·수량을 먼저 정리한다.',
            '창고는 휴게동 2층 원두방 → 베이커리실 좌측 흰 캐비닛 → 3차 보관 장소 순으로 들른다(3차 장소는 원본 확인 필요). 빈 우유 크레이트로 물품을 옮기지 않는다.',
            '택배는 수취인별로 처리해 보관 위치나 사진을 웍스에 공유하고, 보충하지 못한 품목과 후속 조치를 OP1에게 전달한다.',
        ],
    }),
    'marine-open-overview': ('kp-2026-11-26-marine-open-roles', 2, [None] * 8 + [1], {
        'checkBasis': CHECK_BASIS, 'markNew': True,
        'previousChecks': ['담당별 업무를 구분하고 공통 준비를 마친다.', '오픈 준비 중 안전 및 확인 사항을 지킨다.'],
        'mergeChecks': {'2': ['marine-op3', 0], '3': ['marine-op4', 0], '4': ['marine-op5', 0], '5': ['marine-op6', 0]},
    }),
    'marine-op1': ('kp-2026-11-26-marine-op1-stages', 1, [None] * 3, {
        'checkBasis': CHECK_BASIS, 'markNew': True,
        'previousChecks': ['OP1 담당 업무와 확인 사항에 따라 오픈 준비를 수행한다.'],
    }),
    'marine-op2': ('kp-2026-11-26-marine-op2-stages', 1, [None] * 3, {
        'checkBasis': CHECK_BASIS, 'markNew': True,
        'previousChecks': ['OP2 담당 업무와 확인 사항에 따라 오픈 준비를 수행한다.'],
    }),
    'marine-facilities': ('kp-2026-11-26-marine-facilities-sessions', 4, [0], {
        'checkBasis': CHECK_BASIS, 'preserveCompletion': True, 'markNew': True,
        'previousTitle': '조명·자동문·폴딩도어·차수막 조작',
        'previousChecks': ['정원과 실내 조명 위치를 확인하고 전원을 조작한다.',
                           '정문 자동문의 작동 기준을 확인한다.',
                           '폴딩도어 열기·닫기 순서와 확인 사항을 지킨다.',
                           '차수막 설치 절차와 이상 발생 시 조치를 확인한다.'],
        'transferSteps': {'marine-automatic-door': [1], 'marine-folding-door': [2], 'marine-flood-barrier': [3]},
    }),
    'marine-sound': ('kp-2026-11-26-marine-sound-split', 3, [0] + [None] * 7, {
        'checkBasis': CHECK_BASIS,
        'previousTitle': '음향 장비 전원·설정·동기화 복구',
        'previousChecks': [
            '장비와 HEOS 앱의 역할 및 기본 설정을 확인한다.',
            '오픈·마감 시 음향 장비의 전원을 정해진 순서로 조작한다.',
            '음악 싱크나 장비 탐색·출력 이상을 상황별 절차에 따라 확인한다.',
        ],
    }),  # 기존 1번만 승계하고 분리된 업무·상황은 재확인한다. 기존 완료는 이력 보존.
    'grinder-blade': ('kp-2026-11-24-grinder-models', 4, [None] * 3, {
        'checkBasis': CHECK_BASIS,
        'previousTitle': '그라인더 날 분해·청소',
        'previousChecks': [
            '대상과 원본: EK43는 매장사업부 공통 SOP, Robur S·Major VP는 본점 SOP를 따른다. 해당 기종의 분해·조립 교육을 받은 담당자가 확인 관리자 승인 아래 한다.',
            '준비: 현재 분쇄 설정을 기록하고 전원 플러그를 뽑아 회전이 멈춘 것을 확인 → 호퍼·잔여 원두 제거 → 공구·브러시·진공청소기·부품 트레이 준비. 나사·부품은 위치별로 두고, 날 절삭면을 맨손으로 만지지 않는다.',
            '분쇄실에 물이나 임의의 세척제·윤활제를 쓰지 않는다. 나사 여러 개 체결부는 조금씩 번갈아 조인다. Major VP 중앙의 큰 볼트는 풀지 않고, Robur S 하부 날 중앙 너트(1개)는 교육받은 담당자만 다룬다.',
            '완료 후 분리했던 부품이 모두 제자리인지, 분쇄실·토출구에 공구·천·이물이 없는지 확인한다. 이상 저항·유격·소음이 있으면 가동하지 말고 보고한다. 체결 토크·시험 가동 기준 등 기종별 현장 승인 항목은 시행 전 확인이 필요하다.',
        ],
        'addedSteps': {'grinder-blade-robur-s': 3, 'grinder-blade-major-vp': 3},
        'markNew': True, 'archiveAnyLength': True,
    }),  # 통합 교육 이력은 보존하고 기종별 완료는 재확인한다(새 교육도 4칸이므로 신규 기록을 구별).
    'floor-weekly': ('kp-2026-11-13-weekly-days', 9, [None] * 6, {
        'checkBasis': CHECK_BASIS,
        'previousTitle': '요일별 주간 위생 업무',
        'previousChecks': [
            '월요일 업무', '화요일 업무', '수요일 업무', '목요일 업무', '금요일 업무', '토요일 업무', '일요일 업무',
            '당일 요일 항목을 수행하고, 격주 항목은 직전 주에 했는지 확인한다.',
            '다음 날 근무자는 수요일 시향돔의 원두와, 목요일에 세척한 시럽병·설탕병의 내용물을 채운다.',
        ],
        'addedSteps': {'floor-weekly-tue': 8, 'floor-weekly-wed': 7, 'floor-weekly-thu': 7,
                       'floor-weekly-fri': 6, 'floor-weekly-sat': 4, 'floor-weekly-sun': 5},
    }),  # 기존 요일 단위 완료를 새 업무별 체크에 복제하지 않고 이력에 보존
    'stock-beans': ('kp-2026-11-02-1kg', 4, [0, 1, 3]),  # 11/02: 3번 '1kg 예외' 삭제
    'safety-greet': ('kp-2026-11-11-expression-examples', 5, [0, 1, 2, None, 3, 4]),  # 응대 표현 교육 4번 추가
    'esp-shift': ('kp-2026-11-12-op1-split', 3, [None, None, None, None, 1, 2], {
        'checkBasis': CHECK_BASIS,
        'previousChecks': [
            'OP1은 출근 준비와 수질 측정·기록을 마친 뒤, 직전 날짜의 데이터를 참고해 에스프레소를 추출·시음하고 당일 세팅을 조정한다.',
            'CL1 교대: OP1에게 추출 상태를 구두로 인계받고, 칼리브레이션과 실시간 메이킹을 함께 하며 결과를 구두로 공유한다.',
            'CL1 마감: 머신·메이킹·에스프레소 스테이션을 마감한 뒤 정산·보고로 이어진다.',
        ],
    }),  # 원래 1번을 네 문항으로 분리: 원래 체크는 이력으로 보관하고 재확인
}
# 11/24: 기종별 첫 문항 삭제는 통합 교육 분리 이후 순서대로 적용한다.
# 남은 세 문항의 체크·확인자·일시·완료는 유지하고 삭제 전 기록을 보존한다.
_GRINDER_FIRST_REMOVALS = {'grinder-blade': ('kp-2026-11-24-grinder-remove-first',
                   4,
                   [1, 2, 3],
                   {'checkBasis': 'trainer-2026-10-30',
                    'previousTitle': 'Mahlkönig EK43 날 분해·청소',
                    'previousChecks': ['EK43의 작업 범위와 담당자·관리자의 역할을 확인한다.',
                                       'EK43의 분쇄 설정을 기록하고 전원 차단과 안전한 분해 준비를 수행한다.',
                                       'EK43의 날과 관련 부품을 순서와 방향에 맞춰 분해·청소·재조립한다.',
                                       'EK43의 조립 상태와 현장 승인 기준을 확인하고 이상 시 가동을 중단·보고한다.'],
                    'preserveCompletion': True,
                    'markNew': True}),
 'grinder-blade-robur-s': ('kp-2026-11-24-grinder-remove-first',
                           4,
                           [1, 2, 3],
                           {'checkBasis': 'trainer-2026-10-30',
                            'previousTitle': 'Mazzer Robur S 날 분해·청소',
                            'previousChecks': ['Robur S의 작업 범위와 담당자·관리자의 역할을 확인한다.',
                                               'Robur S의 분쇄 설정을 기록하고 전원 차단과 안전한 분해 준비를 수행한다.',
                                               'Robur S의 날과 토출구 부품을 정해진 절차에 따라 분해·청소·재조립한다.',
                                               'Robur S의 조립 상태와 현장 승인 기준을 확인하고 이상 시 가동을 중단·보고한다.'],
                            'preserveCompletion': True,
                            'markNew': True}),
 'grinder-blade-major-vp': ('kp-2026-11-24-grinder-remove-first',
                            4,
                            [1, 2, 3],
                            {'checkBasis': 'trainer-2026-10-30',
                             'previousTitle': 'Mazzer Major VP 날 분해·청소',
                             'previousChecks': ['Major VP의 작업 범위와 담당자·관리자의 역할을 확인한다.',
                                                'Major VP의 분쇄 설정을 기록하고 전원 차단과 안전한 분해 준비를 수행한다.',
                                                'Major VP의 중앙 큰 볼트를 풀지 않고 날과 분쇄실을 청소한 뒤 재조립한다.',
                                                'Major VP의 실물 구조·조립 상태와 현장 승인 기준을 확인하고 이상 시 가동을 중단·보고한다.'],
                             'preserveCompletion': True,
                             'markNew': True})}
for _ident, _move in _GRINDER_FIRST_REMOVALS.items():
    if _ident == 'grinder-blade':
        KP_MOVES[_ident][3]['next'] = [_move]
    else:
        KP_MOVES[_ident] = _move


# 12/01 공통 위생 새 문항 및 지점별 기준·마린 발주 방법 재확인. 이전 완료/확인자는 이력 보존.
KP_MOVES.update({'welcome-hygiene': ('kp-2026-12-01-welcome-hygiene',
                     4,
                     [0, 1, 2, 3, None],
                     {'checkBasis': 'trainer-2026-10-30',
                      'markNew': True,
                      'checkMetadata': ['teacherBranch'],
                      'completionMetadata': ['completedBranch'],
                      'previousTitle': '잔을 다루기 전 위생 확인',
                      'previousChecks': ['컵의 립(입 닿는 부분)을 잡지 않는다.',
                                         '쓸 때마다 립 부분의 청결, 금 간 곳, 비린내를 확인한다.',
                                         '손은 출근 직후, 포지션을 바꿀 때, 화장실 이용·청소·쓰레기 배출 뒤, 쓰레기통을 만진 뒤에 씻는다.',
                                         '앞치마는 근무 전에 청결을 확인하고 오염되면 교체한다. 바 안에서는 입거나 벗지 않는다.']}),
 'marine-welcome-hygiene': ('kp-2026-12-01-marine-welcome-hygiene',
                            3,
                            [0, 1, 2, None],
                            {'checkBasis': 'trainer-2026-10-30',
                             'markNew': True,
                             'checkMetadata': ['teacherBranch'],
                             'completionMetadata': ['completedBranch'],
                             'previousTitle': '잔을 다루기 전 위생 확인',
                             'previousChecks': ['출근 직후·포지션 변경 시 등 정해진 시점에 손을 씻는다.',
                                                '잔과 컵은 립 부분을 잡지 않고 사용 전 상태를 확인한다.',
                                                '식품·위생용품과 폐기물은 기준에 따라 다룬다.']}),
 'yeongdo-welcome-hygiene': ('kp-2026-12-01-yeongdo-welcome-hygiene',
                             4,
                             [0, 1, 2, None, None],
                             {'checkBasis': 'trainer-2026-10-30',
                              'markNew': True,
                              'checkMetadata': ['teacherBranch'],
                              'completionMetadata': ['completedBranch'],
                              'previousTitle': '잔을 다루기 전 위생 확인',
                              'previousChecks': ['어깨선 이상 긴 머리는 묶고 앞머리는 이마가 보이게 고정하며, 향수·강한 향 제품은 쓰지 않는다.',
                                                 '출근 직후·포지션 변경 시, 쓰레기통 접촉 후, 화장실 이용·청소·쓰레기 배출 후에 손을 씻는다.',
                                                 '잔의 립 부분을 잡지 않고 사용할 때마다 청결·금·비린내를 확인한다. 도마에는 식품만 올리고 위생장갑은 '
                                                 '재사용하지 않는다.',
                                                 '워크 자켓은 화장실 이용 전에 벗고, 손톱은 짧게, 장신구는 허용 범위만 착용한다. 머문 공간은 사용 후 '
                                                 '정돈한다.']}),
 'domoheon-welcome-hygiene': ('kp-2026-12-01-domoheon-welcome-hygiene',
                              4,
                              [0, 1, None, 3, None],
                              {'checkBasis': 'trainer-2026-10-30',
                               'markNew': True,
                               'checkMetadata': ['teacherBranch'],
                               'completionMetadata': ['completedBranch'],
                               'previousTitle': '잔을 다루기 전 위생 확인',
                               'previousChecks': ['긴 머리는 묶고 앞머리는 이마가 보이게 고정하며 향 제품은 쓰지 않는다. 출근 직후·포지션 변경·쓰레기 '
                                                  '처리·화장실 이용 후 손을 씻는다.',
                                                  '잔의 립 부분을 잡지 않고 매번 청결·금·비린내를 확인한다. 도마에는 식품만 올리고 위생장갑은 '
                                                  '재사용하지 않는다.',
                                                  '고객 공간에는 쓰레기통을 두지 않고 반납물과 쓰레기는 직원이 바 내부에서 처리한다.',
                                                  '화장실 이용 전 백바 창고에서 앞치마를 벗고, 손톱·장신구 기준을 지키며, 머문 공간은 정돈한다.']}),
 'marine-ordering': ('kp-2026-12-01-marine-ordering',
                     3,
                     [0, None, 2],
                     {'checkBasis': 'trainer-2026-10-30',
                      'markNew': True,
                      'checkMetadata': ['teacherBranch'],
                      'completionMetadata': ['completedBranch'],
                      'previousTitle': '비품·재료 안전재고 확인과 발주 요청',
                      'previousChecks': ['부족 품목과 발주 담당자를 확인해 정해진 채널로 요청한다.',
                                         '관련 시트와 품목별 안전재고·발주 기준을 확인한다.',
                                         '발주 요청 시 원본의 주의사항을 지킨다.']})})


# 12/01 승인된 동일 문장·근거 중복 체크 삭제. 남는 체크·완료는 유지하고 삭제 전 전체 기록 보존.
_DEDUP_CHECK_REMOVALS = {'bar-supply': ('kp-2026-12-01-dedup-bar-supply',
                5,
                [1, 2, 3, 4],
                {'checkBasis': 'trainer-2026-10-30',
                 'preserveCompletion': True,
                 'markNew': True,
                 'checkMetadata': ['teacherBranch'],
                 'previousTitle': '정리 포지션 ② 얼음·일회용품·향미카드 보충',
                 'previousChecks': ['정리 포지션은 반납 트레이·식기 정리·세척, 기물 원위치, 일회용품·향미카드·얼음 보충을 맡는다(LV1 이상).',
                                    '바 내부 냅킨·물티슈·일회용 포크 잔량을 확인해 부족한 품목을 채운다. 일회용품 여분은 3동 1층 창고에서 가져온다.',
                                    '픽업바 향미카드 잔량을 확인해 부족한 카드를 채운다.',
                                    '브루잉바·메이킹바 아이스케빈의 얼음 잔량을 수시로 본다. 브루잉바는 스테인리스 피처로 임시 제공 후 아이스케빈을 제빙기로 옮겨 채우고, 메이킹바는 '
                                    '피처로 날라 채운다.',
                                    '직접 채우기 어려우면 "브루잉바 얼음 부탁드립니다!", "메이킹바 얼음 부탁드립니다!"라고 요청한다.']}),
 'marine-facility-report': ('kp-2026-12-01-dedup-marine-facility-report',
                            3,
                            [1, 2],
                            {'checkBasis': 'trainer-2026-10-30',
                             'preserveCompletion': True,
                             'markNew': True,
                             'checkMetadata': ['teacherBranch'],
                             'previousTitle': '시설·기물 이상과 QA 보고·인계',
                             'previousChecks': ['이상 발견 시 초기 안전을 확보하고 메인바리스타에게 보고한다.',
                                                '유형별 대응과 QA 인계·서면 보고를 수행한다.',
                                                '긴급 상황의 연락 및 교대 인계·완료 확인 기준을 지킨다.']}),
 'marine-menu-recipe': ('kp-2026-12-01-dedup-marine-menu-recipe',
                        2,
                        [0],
                        {'checkBasis': 'trainer-2026-10-30',
                         'preserveCompletion': True,
                         'markNew': True,
                         'checkMetadata': ['teacherBranch'],
                         'previousTitle': '메뉴·온도 구분과 메뉴 제한',
                         'previousChecks': ['에스프레소는 2샷 기준으로 제공하며, 샷 중량은 매일 아침 세팅을 참고한다. 메뉴별 HOT·ICED 계량과 제공 기준은 레시피 '
                                            '문서에서 찾는다.',
                                            '커피 음료의 메뉴별 기준표와 제조·제공 순서를 확인한다.']}),
 'marine-stock-beans': ('kp-2026-12-01-dedup-marine-stock-beans',
                        2,
                        [0],
                        {'checkBasis': 'trainer-2026-10-30',
                         'preserveCompletion': True,
                         'markNew': True,
                         'checkMetadata': ['teacherBranch'],
                         'previousTitle': '음료용 원두 전환·자가사용·이카운트 구분',
                         'previousChecks': ['다음 날 사용할 음료용 전환 원두를 확인해 이카운트에서 「마린시티 매장 → 마린시티 음료용」으로 창고이동한다.',
                                            '음료용 전환 원두의 창고이동과 원두·판매 상품의 자가사용 처리를 구분한다.']}),
 'marine-bean-flavor': ('kp-2026-12-01-dedup-marine-bean-flavor',
                        3,
                        [0, 1],
                        {'checkBasis': 'trainer-2026-10-30',
                         'preserveCompletion': True,
                         'markNew': True,
                         'checkMetadata': ['teacherBranch'],
                         'previousTitle': '원두별 특징·향미·레시피·브루잉 방향성',
                         'previousChecks': ['브루잉 이론 학습 항목: 모모스 원두의 산지·수확·입고 시기·로스터기, 가공방식(내추럴·워시드·허니·현대 방식), V형·플랫베드 '
                                            '드리퍼 차이, 분쇄 입도(마이크로미터), 모모스 추천 레시피의 종류·변수 범위와 선택 이유.',
                                            '공부 자료는 「브루잉 실험 설계 매뉴얼」과 관련 가이드다. 업무문서 폴더에는 없어 교육자에게 위치를 확인한다.',
                                            '브루잉 계량표와 제공 기준을 확인한다.']}),
 'yeongdo-safety-report': ('kp-2026-12-01-dedup-yeongdo-safety-report',
                           4,
                           [0, 1],
                           {'checkBasis': 'trainer-2026-10-30',
                            'preserveCompletion': True,
                            'markNew': True,
                            'checkMetadata': ['teacherBranch'],
                            'previousTitle': '설비·가구 이상과 고객 안전 보고',
                            'previousChecks': ['이상 기물의 위치·증상·위험을 안전한 거리에서 확인하고, 사용을 멈춰 접근을 막으며, 시각·위치·기물명·증상·사진을 확보한다.',
                                               '근무 중인 바 메인(오픈 시 OP1)에게 즉시 구두 보고하고, 바 메인은 권한 범위에서만 선조치한다.',
                                               '해결되지 않으면 QA담당자에게 구두 보고 후 NAVER WORKS 개인 메시지로 서면 보고한다.',
                                               '미해결 건은 다음 근무자에게 인계하고 수신을 확인한다. 사용 재개는 QA담당자가 승인한다. 승인 없는 분해·반복 재가동은 하지 '
                                               '않는다.']}),
 'yeongdo-bakery-showcase': ('kp-2026-12-01-dedup-yeongdo-bakery-showcase',
                             3,
                             [0, 2],
                             {'checkBasis': 'trainer-2026-10-30',
                              'preserveCompletion': True,
                              'markNew': True,
                              'checkMetadata': ['teacherBranch'],
                              'previousTitle': '쇼케이스·베이커리 재고 확인',
                              'previousChecks': ['쇼케이스에는 네임택과 함께 진열하고 재고가 없으면 치우며, 하절기에는 문을 닫아 둔다.',
                                                 '현금영수증·베이커리 재고(픽업대 수납장·커피바·랩실·백바 냉장고)·베이커리 포장 등 상황별 처리 기준을 따르고, 재출력 '
                                                 '화면은 교육받은 뒤 조작한다.',
                                                 '베이커리 종류별 실물 수량 = 접수 주문 수량 + POS 잔여 수량으로 대조하고, 다르면 POS를 수정해 OP1에게 '
                                                 '보고한다.']}),
 'yeongdo-daily-closing': ('kp-2026-12-01-dedup-yeongdo-daily-closing',
                           4,
                           [0, 2, 3],
                           {'checkBasis': 'trainer-2026-10-30',
                            'preserveCompletion': True,
                            'markNew': True,
                            'checkMetadata': ['teacherBranch'],
                            'previousTitle': 'OP2 퇴근 전 점검·보충·인계',
                            'previousChecks': ['OP2는 15:00에 퇴근 준비를 시작해 16:30까지 마치고 OP1에게 확인받는다. 입고 상품 이카운트 입력은 MD2가 당일 '
                                               '처리한다.',
                                               '베이커리 종류별 실물 수량 = 접수 주문 수량 + POS 잔여 수량으로 대조하고, 다르면 POS를 수정해 OP1에게 보고한다.',
                                               '입고 상품은 전표와 대조해 일치하면 메인 담당자에게, 다르면 MD2에게 전달한다.',
                                               'OP1은 완료 항목별 기준으로 오픈조 퇴근 준비 완료를 최종 확인한다.']}),
 'yeongdo-bar-supply': ('kp-2026-12-01-dedup-yeongdo-bar-supply',
                        2,
                        [0],
                        {'checkBasis': 'trainer-2026-10-30',
                         'preserveCompletion': True,
                         'markNew': True,
                         'checkMetadata': ['teacherBranch'],
                         'previousTitle': '정리 ② 얼음·일회용품·향미카드 보충',
                         'previousChecks': ['일회용품·향미카드는 잔량을 보고 락커룸·중앙 창고 여분으로 채우고, 아이스케빈 얼음은 백바 제빙기에서 보충하거나 동료에게 요청한다.',
                                            '오염된 행주는 바로 바꾸고 13시에 커피바 행주를 모두 새것으로 교체한다. 얼음은 직접 보충하되 어려우면 정리 담당자에게 '
                                            '요청한다.']}),
 'yeongdo-orders-smart': ('kp-2026-12-01-dedup-yeongdo-orders-smart',
                          5,
                          [0, 1, 2],
                          {'checkBasis': 'trainer-2026-10-30',
                           'preserveCompletion': True,
                           'markNew': True,
                           'checkMetadata': ['teacherBranch'],
                           'previousTitle': '스마트오더 접수·확인·제조 전달',
                           'previousChecks': ['스마트오더는 고객이 QR 링크로 직접 주문하는 시스템이고, 접수·완료 알림은 카카오톡으로 간다.',
                                              '수락 전 품절이면 「거절」을 누른다(자동 취소·환불·알림, 따로 환불하지 않음). 수락 후 품절이면 메인 바리스타에게 바로 '
                                              '보고해 처리 방법과 고객 연락 담당을 정해 받는다.',
                                              '수락 후 취소·변경은 처리한 직원이 제조·픽업 담당에게 주문번호와 변경 내용을 직접 말로 전한다(예: "○○번 스마트오더 취소 '
                                              '건입니다. 제조 및 픽업 진행하지 말아 주세요.").',
                                              '쇼케이스 진열, 실제 입고 수량 기준의 POS·실수량·스마트오더 재고, 스마트오더 메뉴 설명을 대조한다.',
                                              '음료 주문은 픽업바와 주문 유형을 확인한 뒤 KDS 완료를 누르고, 베이커리 단독 주문은 픽업 담당자에게 제공 여부를 확인한 뒤 '
                                              '완료 처리한다.']}),
 'yeongdo-retail-display': ('kp-2026-12-01-dedup-yeongdo-retail-display',
                            2,
                            [0],
                            {'checkBasis': 'trainer-2026-10-30',
                             'preserveCompletion': True,
                             'markNew': True,
                             'checkMetadata': ['teacherBranch'],
                             'previousTitle': '상품 진열·재고 보충·상태 확인',
                             'previousChecks': ['먼저 입고된 상품부터 판매하도록 정리하고, 부족하면 하단 수납장 → 락커룸 순으로 가져와 채운다. 신상품·재입고 상품은 '
                                                '네임택과 함께 잘 보이게 둔다.',
                                                '리테일 진열과 재고, 판매용 원두의 음료용 전환(제조일 기준 8일차), 좌석·테이블·매장 앞 상태를 확인한다.']}),
 'yeongdo-esp-team': ('kp-2026-12-01-dedup-yeongdo-esp-team',
                      2,
                      [0],
                      {'checkBasis': 'trainer-2026-10-30',
                       'preserveCompletion': True,
                       'markNew': True,
                       'checkMetadata': ['teacherBranch'],
                       'previousTitle': '메이킹·브루잉 제조 순서 / 지원 요청',
                       'previousChecks': ['매장 전체를 살펴 각 포지션을 지원하고, 추가 업무나 물품 보충은 필수 포지션 외 인원에게 요청한다.',
                                          '“완료입니다”는 직원 간 제조 순서를 맞추는 신호이며, 브루잉 담당자가 KDS 색(노랑→초록)으로 추출 상황을 알린다.']}),
 'yeongdo-steaming': ('kp-2026-12-01-dedup-yeongdo-steaming',
                      4,
                      [0, 1],
                      {'checkBasis': 'trainer-2026-10-30',
                       'preserveCompletion': True,
                       'markNew': True,
                       'checkMetadata': ['teacherBranch'],
                       'previousTitle': '스티밍과 메뉴별 밀크폼 이해',
                       'previousChecks': ['라떼 기준으로 플랫화이트·카푸치노 등의 차이를 이해하며, 라떼아트 연습과 함께 스티밍을 익힌다.',
                                          '스티밍 이론: 우유의 단백질·지방·유당이 질감을 만든다. 우유는 5℃ 이하로 냉장 보관하고, 스티밍 완료 온도는 55~65℃. 스팀 '
                                          '압력·완드 막힘·원료 상태·스팀 우유 재사용은 스티밍을 방해한다.',
                                          '말차라떼 HOT은 폼 1mm, 60~65℃로 맞춰 다완에 제공한다. 시럽 유무와 시즈널 메뉴 기준도 확인한다.',
                                          '맛사탕 HOT은 직접 만든 사탕 3알을 잔에 넣고 쇼콜라 에스프레소 1샷과 스팀 우유 40g으로 만든다.']}),
 'yeongdo-menu-coffee': ('kp-2026-12-01-dedup-yeongdo-menu-coffee',
                         2,
                         [0],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': True,
                          'markNew': True,
                          'checkMetadata': ['teacherBranch'],
                          'previousTitle': '커피 음료 메이킹',
                          'previousChecks': ['에스프레소 1샷은 약 30g이며, 에스프레소는 데미타스와 피카디 물잔을 함께 내고, 메뉴에 따라 베로나잔·레알레잔 등 지정 잔에 '
                                             '제공한다.',
                                             '메뉴에 맞는 샷을 추출해 메이킹 담당자와 함께 음료를 완성하고, 브루잉 완료 신호를 받으면 주문서 순번을 비교해 제조 순서를 '
                                             '조율한다.']}),
 'yeongdo-esp-shot': ('kp-2026-12-01-dedup-yeongdo-esp-shot',
                      2,
                      [0],
                      {'checkBasis': 'trainer-2026-10-30',
                       'preserveCompletion': True,
                       'markNew': True,
                       'checkMetadata': ['teacherBranch'],
                       'previousTitle': '에스프레소 추출과 메이킹 전달',
                       'previousChecks': ['메뉴에 맞는 샷을 추출해 메이킹 담당자와 함께 음료를 완성하고, 브루잉 완료 신호를 받으면 주문서 순번을 비교해 제조 순서를 조율한다.',
                                          '에스프레소 1샷은 약 30g이며, 에스프레소는 데미타스와 피카디 물잔을 함께 내고, 메뉴에 따라 베로나잔·레알레잔 등 지정 잔에 '
                                          '제공한다.']}),
 'yeongdo-bean-flavor': ('kp-2026-12-01-dedup-yeongdo-bean-flavor',
                         3,
                         [0, 1],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': True,
                          'markNew': True,
                          'checkMetadata': ['teacherBranch'],
                          'previousTitle': '원두별 특징·향미·레시피·브루잉 방향성',
                          'previousChecks': ['브루잉 이론 학습 항목: 모모스 원두의 산지·수확·입고 시기·로스터기, 가공방식(내추럴·워시드·허니·현대 방식), V형·플랫베드 '
                                             '드리퍼 차이, 분쇄 입도(마이크로미터), 모모스 추천 레시피의 종류·변수 범위와 선택 이유.',
                                             '공부 자료는 「브루잉 실험 설계 매뉴얼」과 관련 가이드다. 업무문서 폴더에는 없어 교육자에게 위치를 확인한다.',
                                             '에스프레소 1샷은 약 30g이며, 에스프레소는 데미타스와 피카디 물잔을 함께 내고, 메뉴에 따라 베로나잔·레알레잔 등 지정 잔에 '
                                             '제공한다.']}),
 'yeongdo-stock-beans': ('kp-2026-12-01-dedup-yeongdo-stock-beans',
                         3,
                         [0],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': True,
                          'markNew': True,
                          'checkMetadata': ['teacherBranch'],
                          'previousTitle': '음료용 원두 전환·자가사용·이카운트 구분',
                          'previousChecks': ['판매용 원두는 제조일 기준 8일차에 음료용으로 전환하며, OP2가 오픈 때 점검한다.',
                                             '음료용으로 전환한 원두는 영도매장 → 영도 음료용으로 창고이동하고, 음료에 쓴 원두는 영도 음료용에서 자가사용 처리한다.',
                                             'MD2(메인 바리스타/매니저)는 17:30부터 이카운트 업무를 시작하고, 판매전표와 실제 입고를 대조해 구매입력한다.']}),
 'yeongdo-esp-shift': ('kp-2026-12-01-dedup-yeongdo-esp-shift',
                       6,
                       [0, 1, 2, 3, 4],
                       {'checkBasis': 'trainer-2026-10-30',
                        'preserveCompletion': True,
                        'markNew': True,
                        'checkMetadata': ['teacherBranch'],
                        'previousTitle': '오픈 세팅·Daily Chart / 인계·칼리브레이션 / 마감',
                        'previousChecks': ['출근하면 정수기·에스프레소 머신의 고인 물을 약 2분 흘려보내고, 그동안 행주·냉난방·측정 도구·호퍼 원두를 준비한다.',
                                           'TDS 측정기로 원수·정수를 측정해 기록한다.',
                                           '원수·정수 KH/GH 시료 4개를 20g씩 준비해 시약으로 측정하고 값을 계산한다. 시료가 섞이지 않게 하고 실패하면 처음부터 다시 '
                                           '측정한다.',
                                           'Daily Chart의 수질 데이터와 직전 날짜 세팅 데이터를 참고해 추출·시음하고 당일 에스프레소를 세팅한다.',
                                           '측정값이 평소와 다르면 다시 측정하고, 그래도 20 이상 차이 나면 특이사항을 공유한다.',
                                           'OP1은 오픈 세팅을 Daily Chart에 기록하고, CL1은 OP1에게 추출 상태를 구두로 인계받아 칼리브레이션과 제조를 함께 '
                                           '한다.']}),
 'domoheon-welcome-tasting': ('kp-2026-12-01-dedup-domoheon-welcome-tasting',
                              3,
                              [0, 1],
                              {'checkBasis': 'trainer-2026-10-30',
                               'preserveCompletion': True,
                               'markNew': True,
                               'checkMetadata': ['teacherBranch'],
                               'previousTitle': '시음·향미카드·판매 상품 익히기',
                               'previousChecks': ['1일 차 오리엔테이션 일정에 따라 교육 담당자와 매장·바를 함께 확인한다.',
                                                  '향미카드를 함께 내는 메뉴가 레시피 기준에 정해져 있다.',
                                                  '음료 대기 고객에게 소요 시간을 안내하고, 주문 5건 이내일 때 주로 시음을 제공한다.']}),
 'domoheon-safety-report': ('kp-2026-12-01-dedup-domoheon-safety-report',
                            4,
                            [0, 1],
                            {'checkBasis': 'trainer-2026-10-30',
                             'preserveCompletion': True,
                             'markNew': True,
                             'checkMetadata': ['teacherBranch'],
                             'previousTitle': '설비·가구 이상과 고객 안전 보고',
                             'previousChecks': ['이상 기물의 위치·증상·위험을 안전한 거리에서 확인하고, 사용을 멈춰 접근을 막으며, 시각·위치·기물명·증상·사진을 '
                                                '확보한다.',
                                                '근무 중인 메인 바리스타에게 즉시 구두 보고하고, 메인 바리스타는 권한 범위에서만 선조치한다.',
                                                '해결되지 않으면 QA담당자에게 구두 보고 후 NAVER WORKS 개인 메시지로 서면 보고한다.',
                                                '미해결 건은 다음 근무자에게 인계하고 수신을 확인한다. 승인 없는 분해·전기 수리·반복 재가동은 하지 않는다.']}),
 'domoheon-pickup-cup': ('kp-2026-12-01-dedup-domoheon-pickup-cup',
                         2,
                         [0],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': True,
                          'markNew': True,
                          'checkMetadata': ['teacherBranch'],
                          'previousTitle': '잔·소서를 맞추고 상태 확인하기',
                          'previousChecks': ['베이커리는 단면이 보이게, 향미카드는 지정 메뉴에 그림이 위로(하바나는 원두 이름이 위로), 잔 손잡이는 오른쪽으로 두고 T/O '
                                             'ICE에는 빨대를 준다.',
                                             '잔의 립 부분을 잡지 않고 매번 청결·금·비린내를 확인한다. 도마에는 식품만 올리고 위생장갑은 재사용하지 않는다.']}),
 'domoheon-menu-glass': ('kp-2026-12-01-dedup-domoheon-menu-glass',
                         3,
                         [1, 2],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': True,
                          'markNew': True,
                          'checkMetadata': ['teacherBranch'],
                          'previousTitle': '매장·포장 고객 제공 차이',
                          'previousChecks': ['음료 동반 여부·매장/포장·주문 수량에 따라 제공 시점과 방법을 정하고, 포장 후 수량과 메뉴를 더블 체크한다.',
                                             '매장 이용 고객은 진동벨로, 포장 고객은 페이히어 카카오 알림으로 호출한다.',
                                             'T/O ICE 음료에는 빨대를 준다.']}),
 'domoheon-supplies-op3': ('kp-2026-12-01-dedup-domoheon-supplies-op3',
                           3,
                           [0, 2],
                           {'checkBasis': 'trainer-2026-10-30',
                            'preserveCompletion': True,
                            'markNew': True,
                            'checkMetadata': ['teacherBranch'],
                            'previousTitle': 'OP3 비품 채우기',
                            'previousChecks': ['OP3는 5인 출근이 가능한 날 편성하며, 오전 설거지·베이커리 진열·라운딩을 맡는다.',
                                               '픽업대 소모품의 백바 창고 유지량은 픽업대 유지량의 3배이며, 현장과 창고의 부족분을 각각 확인해 보충한다. 향미카드는 판매 '
                                               '중인 원두에 맞춘다.',
                                               '물품은 백바·1층 창고·지하창고에 나눠 보관하며, 식후 리테일 진열장을 점검해 페이히어 재고와 실물을 대조한다.']}),
 'domoheon-supplies-op2': ('kp-2026-12-01-dedup-domoheon-supplies-op2',
                           4,
                           [0, 1, 2],
                           {'checkBasis': 'trainer-2026-10-30',
                            'preserveCompletion': True,
                            'markNew': True,
                            'checkMetadata': ['teacherBranch'],
                            'previousTitle': 'OP2 비품 채우기',
                            'previousChecks': ['OP2는 부재료·논커피, OP3는 베이커리·라운딩·오전 설거지, MD1은 리테일, CL1·CL4는 마감 정돈을 맡는다.',
                                               '픽업대 소모품의 백바 창고 유지량은 픽업대 유지량의 3배이며, 현장과 창고의 부족분을 각각 확인해 보충한다. 향미카드는 판매 '
                                               '중인 원두에 맞춘다.',
                                               '재고가 부족하면 담당업무 리스트에서 담당자를 찾아 네이버웍스에서 태그해 요청하고, 내역을 「[바리스타팀] 도모헌」 방에 '
                                               '공유한다.',
                                               '16:00부터 전체 재고를 확인해 보충 품목·수량을 정리하고, 메밀·설탕 시럽 등 부재료와 다음 영업용 우유를 준비한다.']}),
 'domoheon-daily-role': ('kp-2026-12-01-dedup-domoheon-daily-role',
                         2,
                         [0],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': True,
                          'markNew': True,
                          'checkMetadata': ['teacherBranch'],
                          'previousTitle': 'OP2 담당 구역과 오픈 준비',
                          'previousChecks': ['출근 시 당일 커피 라인업과 웍스 전달 사항, 주간 위생 차트, 오픈 라운딩 체크리스트를 확인한다. OP1 08:00, OP2 '
                                             '08:30, OP3 09:00 출근이다.',
                                             'OP1은 수질·배치브루·핸드드립 세팅과 바·재료·매장 준비, OP2는 부재료·논커피 베이스와 논커피 제조, OP3는 오전 '
                                             '설거지·베이커리 진열·라운딩을 맡는다.']}),
 'domoheon-open': ('kp-2026-12-01-dedup-domoheon-open',
                   6,
                   [1, 2, 3, 4, 5],
                   {'checkBasis': 'trainer-2026-10-30',
                    'preserveCompletion': True,
                    'markNew': True,
                    'checkMetadata': ['teacherBranch'],
                    'previousTitle': 'OP1 출입·전원·수질 측정·배치브루·핸드드립 세팅',
                    'previousChecks': ['출근 시 당일 커피 라인업과 웍스 전달 사항, 주간 위생 차트, 오픈 라운딩 체크리스트를 확인한다. OP1 08:00, OP2 08:30, '
                                       'OP3 09:00 출근이다.',
                                       'OP1은 본관과 모모스 입구에서 카드키로 출입하고, 폴딩도어 개방은 날씨에 따라 정하며 냉난방·전원을 준비한다.',
                                       '에스프레소 머신이 없는 도모헌점은 정수기 배수만 하고, 그동안 준비 업무를 함께 한다.',
                                       '원수 ppm → 정수 ppm → 원수·정수 GH·KH 순으로 측정해 기록하고, FETCO 배치브루(2대, 설정값 4개)와 핸드드립을 '
                                       '세팅한다.',
                                       '수질 데이터가 Daily Chart에 기록됐는지 확인하고, 에스프레소 세팅 대신 배치브루 추출을 진행한다.',
                                       '「Daily Chart_도모헌」에 환경·수질·배치브루 레시피와 배치커피·카페오레 농도·수율·코멘트를 기록하고, OP1이 오픈 완료와 미완료 '
                                       '인계를 확인한다.']}),
 'domoheon-daily-handover-full': ('kp-2026-12-01-dedup-domoheon-daily-handover-full',
                                  2,
                                  [1],
                                  {'checkBasis': 'trainer-2026-10-30',
                                   'preserveCompletion': True,
                                   'markNew': True,
                                   'checkMetadata': ['teacherBranch'],
                                   'previousTitle': 'OP3 퇴근 전 점검·보충·인계',
                                   'previousChecks': ['같은 동선의 품목을 묶어 수령하고, 보충 결과·미완료·발주 사항을 다음 근무자에게 인계한다. 오퇴준은 17:00에 '
                                                      '끝난다.',
                                                      '직전 근무조 식사 전에 OP → MD → CL 순으로 인계하고, 인수자는 내용을 되짚어 확인한다.']}),
 'domoheon-md-start': ('kp-2026-12-01-dedup-domoheon-md-start',
                       5,
                       [0, 1, 4],
                       {'checkBasis': 'trainer-2026-10-30',
                        'preserveCompletion': True,
                        'markNew': True,
                        'checkMetadata': ['teacherBranch'],
                        'previousTitle': 'MD 출근 직후 업무와 포지션 인계',
                        'previousChecks': ['MD1은 매일 09:30~18:30 근무하고, MD2는 일요일·공휴일이나 행사로 방문이 많을 때 운용한다. 출근하면 웍스 전달 사항과 '
                                           '주간 위생 차트를 확인한다.',
                                           'MD1은 토요일을 제외한 영업일에 이카운트·재고 파악·정산을 맡고, 토요일에는 리테일·베이커리 확인과 라운딩 등 매장 운영을 '
                                           '계속한다.',
                                           '직전 근무조 식사 전에 OP → MD → CL 순으로 인계하고, 인수자는 내용을 되짚어 확인한다.',
                                           '배정된 포지션에서 응대·제조·정리를 하며 요일별 위생업무를 나누어 하고, 진열 상품은 선입선출로 보충한다. 판매용 원두는 제조일로부터 '
                                           '8일 차에 음료용으로 전환해 따로 정리한다.',
                                           '모든 근무자는 식사 후 매장·테라스 라운딩, 진열·베이커리 보충, 재료·베이스 제조 등 공통 루틴을 한다.']}),
 'domoheon-retail-display': ('kp-2026-12-01-dedup-domoheon-retail-display',
                             2,
                             [0],
                             {'checkBasis': 'trainer-2026-10-30',
                              'preserveCompletion': True,
                              'markNew': True,
                              'checkMetadata': ['teacherBranch'],
                              'previousTitle': '상품 진열·재고 보충·상태 확인',
                              'previousChecks': ['먼저 입고된 상품부터 판매하도록 정리하고, 신상품·재입고 상품은 네임택과 함께 잘 보이게 둔다. 부족하면 리테일 수납장에서 '
                                                 '먼저 찾아 채운다.',
                                                 '배정된 포지션에서 응대·제조·정리를 하며 요일별 위생업무를 나누어 하고, 진열 상품은 선입선출로 보충한다. 판매용 원두는 '
                                                 '제조일로부터 8일 차에 음료용으로 전환해 따로 정리한다.']}),
 'domoheon-stock-beans': ('kp-2026-12-01-dedup-domoheon-stock-beans',
                          2,
                          [0],
                          {'checkBasis': 'trainer-2026-10-30',
                           'preserveCompletion': True,
                           'markNew': True,
                           'checkMetadata': ['teacherBranch'],
                           'previousTitle': '음료용 원두 전환·자가사용·이카운트 구분',
                           'previousChecks': ['배정된 포지션에서 응대·제조·정리를 하며 요일별 위생업무를 나누어 하고, 진열 상품은 선입선출로 보충한다. 판매용 원두는 '
                                              '제조일로부터 8일 차에 음료용으로 전환해 따로 정리한다.',
                                              '음료용 전환 원두는 도모헌 매장 → 도모헌 음료용으로 창고이동하고, 음료에 쓴 원두는 도모헌 음료용에서 자가사용 처리한다.']}),
 'domoheon-menu-recipe': ('kp-2026-12-01-dedup-domoheon-menu-recipe',
                          2,
                          [0],
                          {'checkBasis': 'trainer-2026-10-30',
                           'preserveCompletion': True,
                           'markNew': True,
                           'checkMetadata': ['teacherBranch'],
                           'previousTitle': '메뉴·온도 구분과 메뉴 제한',
                           'previousChecks': ['HOT은 따뜻한 음료, ICED는 차가운 음료다. 계량 단위는 g·mL·℃를 구분해 표기하며, 무게와 부피를 같은 값으로 바꾸지 '
                                              '않는다.',
                                              '배치커피는 FETCO CBS2131XTS로 추출하며, 잔별 제공 배합과 머신 추출 프로파일은 구분한다. 오늘의 '
                                              '커피·도모헌·디카페인은 당일 상태에 따라 추출 변수를 조정한다.']}),
 'domoheon-brewing-team': ('kp-2026-12-01-dedup-domoheon-brewing-team',
                           3,
                           [0, 2],
                           {'checkBasis': 'trainer-2026-10-30',
                            'preserveCompletion': True,
                            'markNew': True,
                            'checkMetadata': ['teacherBranch'],
                            'previousTitle': '브루잉 제조·제공 순서 / 지원',
                            'previousChecks': ['주문 확인 → 원두별 레시피 확인·핸드드립 제조 → 픽업 인계 → 주문 구성 대조·완료 처리 공유로 이어진다.',
                                               '페이히어 스위치로 주문과 제조 현황을 보고 메인 바리스타·픽업·배치브루와 제조 순서와 완성 시점을 공유한다. 별도 브루잉 지원 '
                                               '인원은 없다.',
                                               '기물·필터 잔량을 확인해 부족하면 보충을 요청하고, 추출 중 생긴 가루·물기를 정리한다.']}),
 'domoheon-bean-flavor': ('kp-2026-12-01-dedup-domoheon-bean-flavor',
                          3,
                          [0, 1],
                          {'checkBasis': 'trainer-2026-10-30',
                           'preserveCompletion': True,
                           'markNew': True,
                           'checkMetadata': ['teacherBranch'],
                           'previousTitle': '원두별 특징·향미·레시피·브루잉 방향성',
                           'previousChecks': ['브루잉 이론 학습 항목: 모모스 원두의 산지·수확·입고 시기·로스터기, 가공방식(내추럴·워시드·허니·현대 방식), V형·플랫베드 '
                                              '드리퍼 차이, 분쇄 입도(마이크로미터), 모모스 추천 레시피의 종류·변수 범위와 선택 이유.',
                                              '공부 자료는 「브루잉 실험 설계 매뉴얼」과 관련 가이드다. 업무문서 폴더에는 없어 교육자에게 위치를 확인한다.',
                                              '원두별 추출은 도모헌점 최신 브루잉 레시피를 따르고, 제공량과 추출 계량 단위를 구분한다. ICED는 잔의 80~90% 높이로 '
                                              '맞춘다.']})}
KP_MOVES.update(_DEDUP_CHECK_REMOVALS)


# 2026-12-01 채수민 승인: 8단계 재편. 기존 이동 규칙 뒤에 이어 붙여 과거 이관도 보존한다.
_EIGHT_STAGE_MOVES = {'md-start': ('kp-2026-12-01-eight-stages-md-start',
              5,
              [0, 2, 4],
              {'checkBasis': 'trainer-2026-10-30',
               'preserveCompletion': True,
               'markNew': True,
               'previousTitle': 'MD 출근 직후 업무와 포지션 인계',
               'previousChecks': ['출근하면 당일 네이버웍스 전달 사항과 OP 근무조의 요청 물품을 확인하고, 요청받은 원두 등 물품을 준비한다.',
                                  'MD1은 출근 라운딩 없이 OP1에게 업무를 인계받아 메인 포지션에 바로 투입한다.',
                                  'MD2~MD7은 출근 라운딩으로 매장 위생·컨디션을 점검하고 필요한 정리·비품 보충을 한 뒤, 기존 근무자와 포지션을 인계하고 업무에 투입한다. 세부 '
                                  '점검 기준은 「라운딩 점검 기준」을 따른다.',
                                  'MD7은 전날 미처리 재고 조정과 판매용 원두의 전환 누락 여부를 확인해 누락 원두는 바로 전환하고, 리테일 상품(원두·드립백·기타 판매 상품)을 '
                                  '진열대·캐비닛에 보유 재고 범위에서 최대한 보충한다. 업무가 겹치면 메인 바리스타가 우선순위를 정한다.',
                                  '포지션 인계는 직전 근무조가 식사하러 가기 전에 OP → MD → CL 순으로 한다. 인계자는 진행 중인 주문·고객 요청·미완료 업무·이상 사항을 '
                                  '전달하고, 인수자는 전달 내용을 되짚어 확인한다.'],
               'checkMetadata': ['teacherBranch'],
               'completionMetadata': ['completedBranch'],
               'transferSteps': {'md-main-operations': [1, 3]}}),
 'cl-start': ('kp-2026-12-01-eight-stages-cl-start',
              5,
              [0, 2, 3, 4],
              {'checkBasis': 'trainer-2026-10-30',
               'preserveCompletion': True,
               'markNew': True,
               'previousTitle': 'CL 출근 직후 업무',
               'previousChecks': ['출근하면 매출관리·데일리 차트, 베이커리 재고 시트와 웍스 「본점 마감 체크리스트」를 확인한다.',
                                  'CL1은 바 내부 업무에 바로 투입해 OP1과 메이킹 업무를 하며 에스프레소 세팅을 칼리브레이션하고, 필요하면 업무를 배분한다.',
                                  'CL2는 바 내부 업무에 바로 투입해 기존 근무자와 협의한 뒤 포지션을 정한다.',
                                  'CL3는 유제품 정리·바 내부 우유 보충과 진열장 상품 보충을 한 뒤, 기존 근무자와 협의해 포지션을 정하고 업무에 투입한다.',
                                  'CL4는 1·2·3동과 야외 전체를 라운딩한다(화병 물 교체·시든 부분 정리, 매장 컨디션·화장실 비품·청결, 서비스테이블 보충·정돈). 꽃 상태를 '
                                  '발주자에게 공유하고, 여름철에는 모든 화병에 락스 1방울을 넣는다. 이후 기존 근무자와 협의해 포지션을 정한다.'],
               'checkMetadata': ['teacherBranch'],
               'completionMetadata': ['completedBranch'],
               'transferSteps': {'cl1-handover': [1]}}),
 'yeongdo-stock-count': ('kp-2026-12-01-eight-stages-yeongdo-stock-count',
                         4,
                         [0, 1, 2],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': True,
                          'markNew': True,
                          'previousTitle': '재고조사·수량 인계·파손 기록',
                          'previousChecks': ['매장 마감 시 분리 보관한 파손 기물의 종류·상태를 확인하고 파손 기물 칠판 기록과 대조한다.',
                                             '잔깨짐 시트에 파손일·기물명·수량·파손 사유·작성자를 입력하고 칠판과 다시 대조한다.',
                                             '확인되지 않은 사유는 추정해 적지 않고, 파손 조각은 맨손으로 만지지 않는다.',
                                             '전수조사 담당자와 수행 시간은 원본에 [확인 필요]로 남아 있다. 본점의 MD6·MD5 17:00~17:30 기준은 영도점에 '
                                             '적용하지 않는다.'],
                          'checkMetadata': ['teacherBranch'],
                          'completionMetadata': ['completedBranch']}),
 'marine-op2': ('kp-2026-12-01-eight-stages-marine-op2',
                3,
                [0, 1],
                {'checkBasis': 'trainer-2026-10-30',
                 'preserveCompletion': True,
                 'markNew': True,
                 'previousTitle': 'OP2 출근·오픈 업무',
                 'previousChecks': ['네이버웍스 오픈 업무 체크리스트에 따라 매장 오픈 세팅과 완료 항목을 확인한다.',
                                    '오픈 식사 복귀 후 필요한 비품을 확인하고 퇴근 전까지 보충을 완료한다.',
                                    '수요일 장보기 물품을 확인하고 필요한 물품을 발주한다.'],
                 'checkMetadata': ['teacherBranch'],
                 'completionMetadata': ['completedBranch']}),
 'marine-open-overview': ('kp-2026-12-01-eight-stages-marine-open-overview',
                          9,
                          [0, None, 2, 3, 4, 5, 6, 7, 8],
                          {'checkBasis': 'trainer-2026-10-30',
                           'preserveCompletion': False,
                           'markNew': True,
                           'previousTitle': '오픈 담당 역할과 공통 준비',
                           'previousChecks': ['OP1의 오픈 세팅·최종 점검·우천 대응 총괄 역할을 확인한다.',
                                              'OP2의 매장 점검·비품 보충·퇴근 준비·수요일 발주 역할을 확인한다.',
                                              'OP3는 브루잉 포지션을 담당하고 시향돔을 진열한다.',
                                              'OP4는 픽업 포지션을 담당하고 퇴근 전 유제품 재고를 공유한다.',
                                              'OP5는 메이킹 포지션을 담당하고 이상·미완료 사항을 OP1에게 보고한다.',
                                              'OP6는 빵 포지션을 담당하고 이상·미완료 사항을 OP1에게 보고한다. OP7은 홀케어와 리테일 업무를 담당한다.',
                                              'OP 파트타이머는 설거지·주스 소분·아이스크림 소분·미장을 맡고, 담당 업무를 마치면 OP1에게 공유한다.',
                                              '출근 시 당일 업무 정보를 확인하고 담당별 준비 절차를 따른다.',
                                              '오픈 준비 중 안전 및 확인 사항을 지킨다.'],
                           'checkMetadata': ['teacherBranch'],
                           'completionMetadata': ['completedBranch']}),
 'yeongdo-cl2-close': ('kp-2026-12-01-eight-stages-yeongdo-cl2-close',
                       3,
                       [1, 2],
                       {'checkBasis': 'trainer-2026-10-30',
                        'preserveCompletion': True,
                        'markNew': True,
                        'previousTitle': 'CL2 발주·재료·모아이 마감',
                        'previousChecks': ['일일·주간 체크표에 따라 부족 품목을 발주하고 공유한다.',
                                           '평일·주말 기준에 따라 마감 재료 수량을 확인한다.',
                                           '원두를 정리하고 모아이 에스프레소 스테이션을 마감한다.'],
                        'checkMetadata': ['teacherBranch'],
                        'completionMetadata': ['completedBranch']}),
 'marine-stock-count': ('kp-2026-12-01-eight-stages-marine-stock-count',
                        3,
                        [2],
                        {'checkBasis': 'trainer-2026-10-30',
                         'preserveCompletion': True,
                         'markNew': True,
                         'previousTitle': '재고조사·수량 인계·파손 기록',
                         'previousChecks': ['MD3는 17:30부터 이카운트·돈마감을 하고, 18:00에 베이커리 재고를 확인해 재고 0 처리한 뒤 데일리 차트에 빵 재고를 '
                                            '입력한다.',
                                            '당일 판매 상품은 페이히어 대시보드의 판매 수량과 딜리버리 차트를 확인해 「마린시티 매장」 창고로 자가사용 입력한다.',
                                            '마감 때 잔 파손을 최종 점검하고 수기와 구글 시트에 기록한 뒤 당일 전체 수량을 공유한다.'],
                         'checkMetadata': ['teacherBranch'],
                         'completionMetadata': ['completedBranch']}),
 'marine-md-ecount': ('kp-2026-12-01-eight-stages-marine-md-ecount',
                      1,
                      [None, None, None, None, None],
                      {'checkBasis': 'trainer-2026-10-30',
                       'preserveCompletion': False,
                       'markNew': True,
                       'previousTitle': 'MD3 전산 처리·돈마감',
                       'previousChecks': ['MD3의 전산 처리와 돈마감 업무를 원본 기준에 따라 확인한다.'],
                       'checkMetadata': ['teacherBranch'],
                       'completionMetadata': ['completedBranch']}),
 'marine-md-shift': ('kp-2026-12-01-eight-stages-marine-md-shift',
                     3,
                     [0, None, None],
                     {'checkBasis': 'trainer-2026-10-30',
                      'preserveCompletion': False,
                      'markNew': True,
                      'previousTitle': 'MD 출근·포지션 교대·식후 라운딩',
                      'previousChecks': ['출근 준비와 포지션 인계를 수행한다.',
                                         'MD 담당별 영업 중 업무를 확인하고 수행한다.',
                                         '재고를 확인해 수량을 인계하고 식후 공통 라운딩을 수행한다.'],
                      'checkMetadata': ['teacherBranch'],
                      'completionMetadata': ['completedBranch']}),
 'marine-close-shift': ('kp-2026-12-01-eight-stages-marine-close-shift',
                        4,
                        [None, None, None, None, None, None, None],
                        {'checkBasis': 'trainer-2026-10-30',
                         'preserveCompletion': False,
                         'markNew': True,
                         'previousTitle': 'CL 출근·영업 중 업무와 마감',
                         'previousChecks': ['CL 담당별 출근 업무와 유제품 정리·보충 기준을 확인한다.',
                                            '마감 사전 준비 및 담당별 마감 업무를 수행한다.',
                                            '분리배출과 행사 마감·베이커리 보관 기준을 지킨다.',
                                            '최종 확인과 퇴실 절차 및 주의사항을 확인한다.'],
                         'checkMetadata': ['teacherBranch'],
                         'completionMetadata': ['completedBranch']}),
 'domoheon-roles': ('kp-2026-12-01-eight-stages-domoheon-roles',
                    4,
                    [0, 1, None, 3],
                    {'checkBasis': 'trainer-2026-10-30',
                     'preserveCompletion': False,
                     'markNew': True,
                     'previousTitle': '근무조별 배치와 인계 원칙',
                     'previousChecks': ['화·금은 5명(OP1·OP2·OP3·MD1·CL1), 수·목은 4명(OP1·OP2·MD1·CL1)을 배치하며, OP3는 5인 출근이 가능한 '
                                        '날 편성한다.',
                                        'OP1은 수질·배치브루·핸드드립 세팅과 바·재료·매장 준비, OP2는 부재료·논커피 베이스와 논커피 제조, OP3는 오전 설거지·베이커리 '
                                        '진열·라운딩을 맡는다.',
                                        'MD1은 리테일 상품 확인·정산·이카운트를 하고, CL3는 평일 MD1과 같은 업무를 한다. CL1·CL4는 매장 운영 마감을 맡고 최종 '
                                        '마감 확인자는 당일 CL1이다.',
                                        '직전 근무조가 식사 전에 OP → MD → CL 순으로 포지션을 인계하고, 인수자는 전달 내용을 되짚어 확인한다.'],
                     'checkMetadata': ['teacherBranch'],
                     'completionMetadata': ['completedBranch']}),
 'domoheon-md-start': ('kp-2026-12-01-eight-stages-domoheon-md-start',
                       3,
                       [0, 2],
                       {'checkBasis': 'trainer-2026-10-30',
                        'preserveCompletion': True,
                        'markNew': True,
                        'previousTitle': 'MD 출근 직후 업무와 포지션 인계',
                        'previousChecks': ['MD1은 매일 09:30~18:30 근무하고, MD2는 일요일·공휴일이나 행사로 방문이 많을 때 운용한다. 출근하면 웍스 전달 사항과 '
                                           '주간 위생 차트를 확인한다.',
                                           'MD1은 토요일을 제외한 영업일에 이카운트·재고 파악·정산을 맡고, 토요일에는 리테일·베이커리 확인과 라운딩 등 매장 운영을 '
                                           '계속한다.',
                                           '모든 근무자는 식사 후 매장·테라스 라운딩, 진열·베이커리 보충, 재료·베이스 제조 등 공통 루틴을 한다.'],
                        'checkMetadata': ['teacherBranch'],
                        'completionMetadata': ['completedBranch']}),
 'domoheon-cl4-close': ('kp-2026-12-01-eight-stages-domoheon-cl4-close',
                        3,
                        [0, 1, None],
                        {'checkBasis': 'trainer-2026-10-30',
                         'preserveCompletion': False,
                         'markNew': True,
                         'previousTitle': 'CL1·CL4 마감·최종 확인·퇴실',
                         'previousChecks': ['주문 마감 시점(토 제외 17:30, 토 19:30)부터 마감을 시작하며, 당일 근무표로 매장 운영 마감·정산 담당과 최종 확인자를 '
                                            '확인한다.',
                                            '위생업무 → 백바·브루잉 장비 청소 → 배치브루 팟 세척 등 마감 순서를 따르고, 요일별 분리배출 기준을 지킨다.',
                                            '기물 파손 기록 입력을 확인하고, 냉난방·조명·스피커를 끄고 잠금을 확인한 뒤 퇴실한다. 미완료는 웍스 방에 공유한다.'],
                         'checkMetadata': ['teacherBranch'],
                         'completionMetadata': ['completedBranch']}),
 'yeongdo-welcome-ojt': ('kp-2026-12-01-eight-stages-yeongdo-welcome-ojt',
                         3,
                         [0,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None,
                          None],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': False,
                          'markNew': True,
                          'previousTitle': '첫날 OJT 체크 17항목',
                          'previousChecks': ['영도점 신입직원은 공통 입사 절차 후 현장 OJT를 하며, HACCP 관리 시설은 출입하지 않고 위치와 역할만 안내받는다.',
                                             '교육자와 입사자가 함께 1일 차 점검 17항목과 초대 채널·시트를 확인한다.',
                                             '미완료·이상 사항은 조치와 담당·기한을 적고, 수행자와 확인자가 기록을 확인한다.'],
                          'checkMetadata': ['teacherBranch'],
                          'completionMetadata': ['completedBranch']}),
 'domoheon-welcome-ojt': ('kp-2026-12-01-eight-stages-domoheon-welcome-ojt',
                          2,
                          [None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None,
                           None],
                          {'checkBasis': 'trainer-2026-10-30',
                           'preserveCompletion': False,
                           'markNew': True,
                           'previousTitle': '첫날 OJT 체크 17항목',
                           'previousChecks': ['교육자와 입사자가 함께 1일 차 점검 17항목과 초대 채널·시트를 확인한다.',
                                              '미완료·이상 사항은 조치와 담당·기한을 적고, 수행자와 확인자가 기록을 확인한다.'],
                           'checkMetadata': ['teacherBranch'],
                           'completionMetadata': ['completedBranch']})}
for _ident, _migration in _EIGHT_STAGE_MOVES.items():
    if _ident in KP_MOVES:
        _prior = KP_MOVES[_ident]
        if len(_prior) < 4:
            _prior = (*_prior, {})
            KP_MOVES[_ident] = _prior
        _prior[3].setdefault('next', []).append(_migration)
    else:
        KP_MOVES[_ident] = _migration


# 12/02 드라이브 원본 반영: 이전 완료·확인자·시각은 이력 보존, 변경 문항만 재확인.
_DRIVE_SYNC_20261202_MOVES = {'marine-pos': ('kp-2026-12-02-drive-sync-marine-pos',
                3,
                [0, None, 2],
                {'checkBasis': 'trainer-2026-10-30',
                 'preserveCompletion': False,
                 'markNew': True,
                 'previousTitle': '포스 주문·결제·베이커리 업무 전달',
                 'previousChecks': ['공통 운영 기준을 확인하고 주문 내용을 제조팀에 전달한다.',
                                    '상황별 주문·결제 처리 기준을 확인한다.',
                                    '포스 전달사항 기능으로 빵포장·베이커리팀과 업무를 연결한다.'],
                 'checkMetadata': ['teacherBranch'],
                 'completionMetadata': ['completedBranch']}),
 'yeongdo-op-parttime': ('kp-2026-12-02-drive-sync-yeongdo-op-parttime',
                         4,
                         [None, 1, 2, None],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': False,
                          'markNew': True,
                          'previousTitle': 'OP 파트타이머 영업 전 준비·오전 업무·퇴근 전',
                          'previousChecks': ['OP 파트타이머는 07:00~13:00 1명이 근무하며, 영업 전에 식기세척기·시설, 매장 라운딩, 얼음·잔, 베이스, '
                                             '바 재료, 저울, 행주를 준비한다.',
                                             '행주는 종류별 수량과 배치 위치 기준에 맞춰 놓는다.',
                                             '주말에는 08:00~09:00 미들 근무자 출근 전까지 기본 업무와 함께 픽업을 보조한다.',
                                             '세탁·베이커리 정리·맛사탕 1배치 제조는 영업 중에 하고, 13:00 퇴근 전 완료 여부를 메인 바리스타에게 보고하며 '
                                             '미완료 업무는 인계한다.'],
                          'checkMetadata': ['teacherBranch'],
                          'completionMetadata': ['completedBranch']}),
 'yeongdo-materials-common': ('kp-2026-12-02-drive-sync-yeongdo-materials-common',
                              4,
                              [None, None, 2, 3],
                              {'checkBasis': 'trainer-2026-10-30',
                               'preserveCompletion': False,
                               'markNew': True,
                               'previousTitle': '제조량·선입선출·라벨·기한 확인',
                               'previousChecks': ['영도점 재료 제조는 영도 차트 「재료 레시피」 시트를 우선 적용하며, 과채주스와 수국티는 현행 업무에서 '
                                                  '제외한다.',
                                                  '당일 제조 품목과 수량을 확인하고 재료·배합표·도구·베이스통을 준비한 뒤 제조한다.',
                                                  '선입선출과 상미기한을 지키고, 라벨 없는 재료는 쓰지 않으며, 배합 기준은 임의로 바꾸지 않는다. 재료가 '
                                                  '떨어지면 네이버웍스로 공유한다.',
                                                  'OP2는 출근 시 냉장고 재료 현황을 보고 당일 베이스 제조량을 파트타이머에게 전달한다.'],
                               'checkMetadata': ['teacherBranch'],
                               'completionMetadata': ['completedBranch']}),
 'yeongdo-materials-label': ('kp-2026-12-02-drive-sync-yeongdo-materials-label',
                             2,
                             [None, 1],
                             {'checkBasis': 'trainer-2026-10-30',
                              'preserveCompletion': False,
                              'markNew': True,
                              'previousTitle': '주스·시럽 소분·라벨·보관',
                              'previousChecks': ['NIIMBOT 앱 공용 템플릿으로 제품명·제조자·날짜를 고쳐 상미기한 라벨을 붙이고, 선입선출 순서로 보관한다. '
                                                 '주스·설탕시럽은 2층 재료실에서만 소분한다.',
                                                 '설탕시럽은 워터 스테이션 옆 전용 통에 가득 채워 2~3병을 유지한다.'],
                              'checkMetadata': ['teacherBranch'],
                              'completionMetadata': ['completedBranch']}),
 'yeongdo-material-cooltime': ('kp-2026-12-02-drive-sync-yeongdo-material-cooltime',
                               2,
                               [None, None],
                               {'checkBasis': 'trainer-2026-10-30',
                                'preserveCompletion': False,
                                'markNew': True,
                                'previousTitle': '쿨타임 베이스·오트폼 제조',
                                'previousChecks': ['쿨타임 베이스: 디카페인 콜드브루 750g·물 750g·코코넛 시럽 195g(약 15잔), 제조일 포함 7일.',
                                                   '쿨타임 오트폼: 오트우유 1,500g·캐모마일 시럽 150g·엘더플라워 시럽 150g(약 60잔), 제조일 '
                                                   '포함 7일.'],
                                'checkMetadata': ['teacherBranch'],
                                'completionMetadata': ['completedBranch']}),
 'yeongdo-material-matcha': ('kp-2026-12-02-drive-sync-yeongdo-material-matcha',
                             1,
                             [None],
                             {'checkBasis': 'trainer-2026-10-30',
                              'preserveCompletion': False,
                              'markNew': True,
                              'previousTitle': '말차 벌크 제조',
                              'previousChecks': ['말차 벌크: 말차가루 100g·락토프리 우유 1,000g을 5~10분 휘핑하고 거품을 걷어 낸다. 제조일 포함 '
                                                 '3일.'],
                              'checkMetadata': ['teacherBranch'],
                              'completionMetadata': ['completedBranch']}),
 'domoheon-stock-count': ('kp-2026-12-02-drive-sync-domoheon-stock-count',
                          4,
                          [None, None, None, 3],
                          {'checkBasis': 'trainer-2026-10-30',
                           'preserveCompletion': False,
                           'markNew': True,
                           'previousTitle': '재고조사·수량 인계·파손 기록',
                           'previousChecks': ['마감 때 분리 보관한 파손 기물의 종류·상태를 확인하고, 당일 발생 내역과 기물명·수량·손실 유형·사유를 대조한다.',
                                              '「기물 파손 기록」 시트에 발생 당일 한 줄씩 입력하고, 상세 사유는 이카운트 적요에 그대로 쓸 수 있게 적는다.',
                                              '2주 재고실사일에 미입력 행을 모아 이카운트 불량처리하고 입력완료와 입력일을 기록하며, 매니저·점장이 확인한다.',
                                              '확인되지 않은 사유는 추정하지 않고, 파손 조각은 맨손으로 만지지 않는다.'],
                           'checkMetadata': ['teacherBranch'],
                           'completionMetadata': ['completedBranch']})}
for _ident, _migration in _DRIVE_SYNC_20261202_MOVES.items():
    if _ident in KP_MOVES:
        _prior = KP_MOVES[_ident]
        if len(_prior) < 4:
            _prior = (*_prior, {})
            KP_MOVES[_ident] = _prior
        _prior[3].setdefault('next', []).append(_migration)
    else:
        KP_MOVES[_ident] = _migration


# 2026-12-03 채수민 승인: 실행 시점 분리. 같은 원 문항에서 나뉜 칸은 체크·확인자·시각을 그대로 승계한다.
_SHIFT_TIMING_20261203_MOVES = {'workly-attendance': ('kp-2026-12-03-shift-timing-workly-attendance',
                       6,
                       [0, 1, 2, 2, 3, 4, 5],
                       {'checkBasis': 'trainer-2026-10-30',
                        'preserveCompletion': True,
                        'markNew': True,
                        'previousTitle': 'Workly 근무 일정·휴무 신청·출퇴근 기록',
                        'previousChecks': ['Workly에서 휴무를 신청·수정하고 승인·반려 결과를 확인한다.',
                                           '발행된 근무 일정과 변경 알림을 확인한다.',
                                           '실제 출근·퇴근 시각을 기록하고 필요한 연장 승인을 요청한다.',
                                           '배정된 Workly 체크리스트를 실제로 확인한 뒤 완료 상태를 저장한다.',
                                           '근무 기록을 실제 근로 시각과 대조하고 오류가 있으면 수정 요청과 처리 결과를 확인한다.',
                                           '앱 실행이나 출퇴근·휴무 신청에 문제가 생기면 안내된 절차로 확인하고 해결되지 않으면 점장에게 문의한다.'],
                        'checkMetadata': ['teacherBranch'],
                        'completionMetadata': ['completedBranch']}),
 'water-filter': ('kp-2026-12-03-shift-timing-water-filter',
                  4,
                  [0, 0, 1, 2, 3],
                  {'checkBasis': 'trainer-2026-10-30',
                   'preserveCompletion': True,
                   'markNew': True,
                   'previousTitle': '정수기 관리·필터 교체',
                   'previousChecks': ['각 지점의 정수기 설치 위치를 확인한다. OP는 물받침대·외관·출수구의 오염과 물 고임을 확인하고, CL은 하부 물받침대를 '
                                      '세제로 씻어 완전히 말린 뒤 제자리에 둔다.',
                                      '필터는 6개월에 한 번 QA팀이 점검 후 교체한다. 교체 메시지가 뜨면 지점명·정수기 위치와 메시지를 NAVER WORKS에 '
                                      '공유하고 QA 담당자를 태그한다. 직원이 임의로 분해·교체하지 않는다.',
                                      '교체는 QA팀이 한다: 교체 모드 진입 → 도어 열고 기존 필터 분리 → 필터 룸 물기 제거 → 좌측 PRE·우측 PLUS '
                                      '장착 → 자동 세척 약 15분. PRE·PLUS 위치가 바뀌면 고장 위험이 있다.',
                                      '출수 이상·악취·누수를 발견하면 바로 OP1에게 보고하고, OP1이 관리자에게 전달해 QA팀 조치를 요청한다.'],
                   'checkMetadata': ['teacherBranch'],
                   'completionMetadata': ['completedBranch']}),
 'marine-op3-role': ('kp-2026-12-03-shift-timing-marine-op3-role',
                     3,
                     [0, 1, 1, 2],
                     {'checkBasis': 'trainer-2026-10-30',
                      'preserveCompletion': True,
                      'markNew': True,
                      'previousTitle': 'OP3~OP7 포지션 투입',
                      'previousChecks': ['OP3는 브루잉 포지션을 맡고 시향돔을 진열한다.',
                                         'OP4는 픽업 포지션을 맡고, 퇴근 전 매일우유·락토프리·저지방 우유·생크림 재고를 사진으로 찍어 「[바리스타팀] '
                                         '마린시티점」 방에 공유한다.',
                                         'OP5는 메이킹, OP6은 빵 포지션, OP7은 홀케어와 리테일을 맡는다. 상세 업무는 포지션별 문서를 따른다.'],
                      'checkMetadata': ['teacherBranch'],
                      'completionMetadata': ['completedBranch']}),
 'marine-esp-shift': ('kp-2026-12-03-shift-timing-marine-esp-shift',
                      4,
                      [0, 1, 2, 3, 3],
                      {'checkBasis': 'trainer-2026-10-30',
                       'preserveCompletion': True,
                       'markNew': True,
                       'previousTitle': '오픈 세팅·Daily Chart / 인계·칼리브레이션 / 마감',
                       'previousChecks': ['출근 직후 배수와 준비 업무를 병행하고, 준비를 마친 뒤 수질 측정을 시작한다.',
                                          '원수·정수의 TDS와 KH·GH를 측정·계산해 기록하고, 실패하면 다시 측정한다.',
                                          '수질 기록과 직전 날짜 세팅 데이터를 참고해 당일 에스프레소를 세팅한다.',
                                          'OP1은 에스프레소를 세팅해 「[바리스타팀] Daily Chart」(DCS)에 기록하고, CL1은 교대 때 추출 '
                                          '상태를 인계받는다.'],
                       'checkMetadata': ['teacherBranch'],
                       'completionMetadata': ['completedBranch']}),
 'yeongdo-op-parttime': ('kp-2026-12-03-shift-timing-yeongdo-op-parttime',
                         4,
                         [0, 1, 2, 3, 3],
                         {'checkBasis': 'trainer-2026-10-30',
                          'preserveCompletion': True,
                          'markNew': True,
                          'previousTitle': 'OP 파트타이머 영업 전 준비·오전 업무·퇴근 전',
                          'previousChecks': ['OP 파트타이머는 07:00~13:00 1명이 근무하며, 영업 전에 식기세척기·시설, 매장 라운딩, 얼음·잔, '
                                             '바 재료, 저울, 행주를 준비한다.',
                                             '행주는 종류별 수량과 배치 위치 기준에 맞춰 놓는다.',
                                             '주말에는 08:00~09:00 미들 근무자 출근 전까지 기본 업무와 함께 픽업을 보조한다.',
                                             '베이스 제조·세탁·베이커리 정리·맛사탕 1배치 제조는 영업 중에 하고, 13:00 퇴근 전 완료 여부를 메인 '
                                             '바리스타에게 보고하며 미완료 업무는 인계한다.'],
                          'checkMetadata': ['teacherBranch'],
                          'completionMetadata': ['completedBranch']}),
 'yeongdo-md-start': ('kp-2026-12-03-shift-timing-yeongdo-md-start',
                      5,
                      [0, 1, 2, 3, 3, 4],
                      {'checkBasis': 'trainer-2026-10-30',
                       'preserveCompletion': True,
                       'markNew': True,
                       'previousTitle': 'MD 출근 직후 업무와 포지션 인계',
                       'previousChecks': ['출근하면 「[바리스타팀] 영도점」 전달 사항, OP 요청 물품, 주간 위생 차트를 확인한다.',
                                          'MD1(09:00)은 화~토 입고 시 발주·입고 수량을 대조하고, 일치하면 전표 사진과 함께 공유한 뒤 전표를 '
                                          '폐기한다. 일·월은 바로 바에 투입된다.',
                                          '근무조 교대 때 인계자는 진행 중인 주문·요청·미완료·이상을 전달하고, 인수자는 되짚어 확인한다.',
                                          '영업 중에는 전달 사항·요청 물품 확인, 주간 위생 업무, 식후 배송 상품 정리를 나누어 한다.',
                                          '식사 후 바닥·테이블·유리·화장실 등을 공통 라운딩하고, MD 파트타이머는 서비스테이블·화장실·비품·설거지·트레이를 '
                                          '맡는다.'],
                       'checkMetadata': ['teacherBranch'],
                       'completionMetadata': ['completedBranch']}),
 'yeongdo-cl34-close': ('kp-2026-12-03-shift-timing-yeongdo-cl34-close',
                        6,
                        [0, 2, 1, 1, 3, 4, 5],
                        {'checkBasis': 'trainer-2026-10-30',
                         'preserveCompletion': True,
                         'markNew': True,
                         'previousTitle': 'CL3·CL4 꽃 관리·브루잉·마감 정돈',
                         'previousChecks': ['꽃·화분을 관리하고 작업 내용과 상태를 공유한다.',
                                            '정해진 시간에 브루잉 스테이션을 마감한다.',
                                            '주말 CL4는 출근 후 바 업무에 투입한다.',
                                            '테이블·의자를 청소하고 지정된 좌석 배치로 정돈한다.',
                                            '저울·패드·노트북을 지정된 위치에서 충전한다.',
                                            '당일 주간 위생 업무를 확인하고 수행한다.'],
                         'checkMetadata': ['teacherBranch'],
                         'completionMetadata': ['completedBranch']}),
 'domoheon-cl4-close': ('kp-2026-12-03-shift-timing-domoheon-cl4-close',
                        3,
                        [1, 0, 1, 2],
                        {'checkBasis': 'trainer-2026-10-30',
                         'preserveCompletion': True,
                         'markNew': True,
                         'previousTitle': 'CL1·CL4 담당 마감·장비 청소·퇴실 보고',
                         'previousChecks': ['주문 마감 시점(토 제외 17:30, 토 19:30)부터 마감을 시작하며, 당일 근무표로 매장 운영 마감·정산 '
                                            '담당과 최종 확인자를 확인한다.',
                                            '위생업무 → 백바·브루잉 장비 청소 → 배치브루 팟 세척 등 마감 순서를 따르고, 요일별 분리배출 기준을 지킨다.',
                                            '파손 기록과 전원 종료·문단속을 담당 범위에서 수행하고 미완료 사항을 최종 확인자에게 보고한다.'],
                         'checkMetadata': ['teacherBranch'],
                         'completionMetadata': ['completedBranch']}),
 'tasting-coffee': ('kp-2026-12-03-shift-timing-tasting-coffee',
                    4,
                    [0, 1, 2, 3, 3],
                    {'checkBasis': 'trainer-2026-10-30',
                     'preserveCompletion': True,
                     'markNew': True,
                     'previousTitle': '시음 커피',
                     'previousChecks': ['배치브루: EK43 12로 분쇄. HOT 82g·물 1,500mL·완료 후 뜨거운 물 100g 첨수, ICED 90g·물 '
                                        '1,050mL·얼음 2스쿱으로 칠링.',
                                        '순서: 물통에 정수물 계량 → 파란 바스켓에 필터 린싱 → 분쇄 원두 투입·카라페 장착 → 전면 다이얼로 잔수를 고르고 '
                                        '화면의 원두 용량(g) 확인 → 다이얼을 눌러 추출 → 끝나면 스푼으로 저어 농도 균일화 → HOT 첨수 또는 ICED '
                                        '칠링.',
                                        '인스턴트: HOT은 따뜻한 물 80mL에 1포. ICED 블랙은 아메리카노 10포를 뜨거운 물 100g에 녹여 찬물 '
                                        '400g·얼음 10알로 희석.',
                                        '제공 전 메인바리스타들과 맛을 확인하고, 이상이 있으면 제공을 멈추고 구두 보고한다. 하리오 팟에 보관해 당일만 '
                                        '제공하고, 마감 때 잔량을 버리고 팟·스푼을 세척한다.'],
                     'checkMetadata': ['teacherBranch'],
                     'completionMetadata': ['completedBranch']}),
 'marine-tasting': ('kp-2026-12-03-shift-timing-marine-tasting',
                    3,
                    [0, 1, 2, 1],
                    {'checkBasis': 'trainer-2026-10-30',
                     'preserveCompletion': True,
                     'markNew': True,
                     'previousTitle': '시음 커피 요청·확인·보관·제공',
                     'previousChecks': ['필터커피 시음을 요청하고 수령한 커피의 상태를 확인한다.',
                                        '시음 커피의 보관·제공 기준을 지킨다.',
                                        '인스턴트 커피의 온도별 제조 기준과 주의사항을 확인한다.'],
                     'checkMetadata': ['teacherBranch'],
                     'completionMetadata': ['completedBranch']}),
 'yeongdo-tasting-coffee': ('kp-2026-12-03-shift-timing-yeongdo-tasting-coffee',
                            4,
                            [0, 1, 2, 3, 3],
                            {'checkBasis': 'trainer-2026-10-30',
                             'preserveCompletion': True,
                             'markNew': True,
                             'previousTitle': '시음 커피',
                             'previousChecks': ['필터커피 시음은 브루잉 근무자에게 추출을 요청하고, 받은 커피의 상태를 확인해 이상이 있으면 제공하지 않고 '
                                                '보고한다.',
                                                '시음 잔은 듀라렉스 피카디를 쓰고, 시음 커피는 당일 영업 종료까지 제공한 뒤 남은 것은 모두 버린다.',
                                                '인스턴트 ICED는 제품별로 10포를 뜨거운 물 100g에 녹여 찬물·얼음으로 희석하고, HOT은 따뜻한 '
                                                '물 80mL에 1포를 녹인다.',
                                                '손 위생과 기물 청결을 확인하고, 영업 종료 후 시음 기물은 백바로 옮겨 세척한다.'],
                             'checkMetadata': ['teacherBranch'],
                             'completionMetadata': ['completedBranch']})}
for _ident, _migration in _SHIFT_TIMING_20261203_MOVES.items():
    if _ident in KP_MOVES:
        _prior = KP_MOVES[_ident]
        if len(_prior) < 4:
            _prior = (*_prior, {})
            KP_MOVES[_ident] = _prior
        _prior[3].setdefault('next', []).append(_migration)
    else:
        KP_MOVES[_ident] = _migration


# 2026-12-03 채수민 승인: 마린 새 제조 기준 재확인. 과거 증거·완료는 보관하고 해당 칸만 비운다.
_MARINE_MATERIALS_20261203_MOVES = {'marine-materials-common': ('kp-2026-12-03-marine-materials-marine-materials-common',
                             3,
                             [None, None, None],
                             {'checkBasis': 'trainer-2026-10-30',
                              'markNew': True,
                              'previousTitle': '제조 준비·라벨·선입선출·보관',
                              'previousChecks': ['제조할 품목의 재료와 준비 사항을 확인한다.',
                                                 '제조량 전달과 선입선출 등 공통 원칙을 지킨다.',
                                                 '제조한 재료에 라벨을 부착하고 보관 기준을 지킨다.'],
                              'checkMetadata': ['teacherBranch'],
                              'completionMetadata': ['completedBranch']}),
 'marine-material-3': ('kp-2026-12-03-marine-materials-marine-material-3',
                       1,
                       [None],
                       {'checkBasis': 'trainer-2026-10-30',
                        'markNew': True,
                        'previousTitle': '바닐라 연유 제조·소분',
                        'previousChecks': ['바닐라 연유의 재료·계량·작업 순서와 완료 기준을 확인해 제조·소분한다.'],
                        'checkMetadata': ['teacherBranch'],
                        'completionMetadata': ['completedBranch']}),
 'marine-material-5': ('kp-2026-12-03-marine-materials-marine-material-5',
                       1,
                       [None],
                       {'checkBasis': 'trainer-2026-10-30',
                        'markNew': True,
                        'previousTitle': '말차 베이스 제조·소분',
                        'previousChecks': ['말차 베이스의 재료·계량·작업 순서와 완료 기준을 확인해 제조·소분한다.'],
                        'checkMetadata': ['teacherBranch'],
                        'completionMetadata': ['completedBranch']})}
_MARINE_MATERIALS_20261203_MOVES['marine-material-7'] = ('kp-2026-12-03-marine-materials-marine-material-7',
 1,
 [None],
 {'checkBasis': 'trainer-2026-10-30',
  'markNew': True,
  'previousTitle': '주스 소분 제조·소분',
  'previousChecks': ['주스 소분의 재료·계량·작업 순서와 완료 기준을 확인해 제조·소분한다.'],
  'checkMetadata': ['teacherBranch'],
  'completionMetadata': ['completedBranch']})
for _ident, _migration in _MARINE_MATERIALS_20261203_MOVES.items():
    if _ident in KP_MOVES:
        _prior = KP_MOVES[_ident]
        if len(_prior) < 4:
            _prior = (*_prior, {})
            KP_MOVES[_ident] = _prior
        _prior[3].setdefault('next', []).append(_migration)
    else:
        KP_MOVES[_ident] = _migration


# 2026-12-03 채수민 승인: 공통 원본 전환·변경 절차 재확인·전화 문항 삭제.
_COMMON_SOURCE_20261203_MOVES = {'yeongdo-puqpress': ('kp-2026-12-03-common-source-yeongdo-puqpress',
                      4,
                      [None, None, None, None],
                      {'checkBasis': 'trainer-2026-10-30',
                       'markNew': True,
                       'previousTitle': '푹프레스 Q 시리즈 데일리 청소',
                       'previousChecks': ['육각렌치·청소 솔·마른 행주를 준비하고, SET 버튼으로 탬퍼를 청소 위치까지 내린 뒤 전원을 끄고 플러그를 뽑는다.',
                                          '상단 덮개를 열고 육각렌치로 고정 볼트를 풀어 탬퍼를 분리해, 탬퍼·장착부·감지 센서·삽입 공간의 가루를 제거한다.',
                                          '탬퍼·볼트·덮개를 다시 장착하고 청소 모드 종료 후 탬퍼가 원위치로 돌아오는지 확인한다.',
                                          '탬퍼 청소에는 마른 행주만 쓰고 전기부에 물을 뿌리지 않는다. 장착·복귀·센서 이상은 사용을 멈추고 메인 바리스타에게 '
                                          '보고한다.'],
                       'previousSources': [{'document': {'id': 'yeongdo-doc-puqpress',
                                                         'folder': 'ST-004_영도점/장비·기기 관리',
                                                         'file': '푹프레스_데일리_청소_절차_261118_SOP.docx',
                                                         'revised': '2026-11-18',
                                                         'sha1': '8e114dd552f750c7f8dcffdc73fbd9b0af2aff8d',
                                                         'folderKey': 'QDIwMDEwMDAwMDA1NDg5MDN8MzQ3MjYxMzc4NDAzMDg3MDUzNnxEfDA',
                                                         'basis': '드라이브 원본·docs-check 확인 2026-11-26 · 이재현 영도점 근거 '
                                                                  '문서 승인 2026-11-26'},
                                            'sections': [{'no': '5.1',
                                                          'title': '준비 사항',
                                                          'level': 2,
                                                          'paragraphs': ['준비물: 육각렌치(장비 전용), 청소 솔, 마른 행주, 깨끗한 행주. '
                                                                         '영업 종료 후 기기의 청소 위치 이동 기능을 사용한다.'],
                                                          'tables': [],
                                                          'images': 0,
                                                          'photos': [],
                                                          'chars': 69,
                                                          'hash': '323da0635331',
                                                          'kind': '서술'},
                                                         {'no': '5.2.1',
                                                          'title': '청소 단계 사진 안내',
                                                          'level': 3,
                                                          'paragraphs': [],
                                                          'tables': [{'header': ['① 측면 조작부 참고 (절차 1)',
                                                                                 '② 상단 덮개 위치 확인 (절차 3)'],
                                                                      'rows': [['③ 육각렌치로 고정 볼트 풀기 (절차 4)',
                                                                                '④ 고정 볼트 분해 중 기기 지지 (절차 4)'],
                                                                               ['⑤ 탬퍼 베이스 분리 부위 (절차 5)', '']]}],
                                                          'images': 5,
                                                          'photos': [{'id': 'ed75a4de961d',
                                                                      'w': 976,
                                                                      'h': 615,
                                                                      'alt': '',
                                                                      'row': {'header': [],
                                                                              'cells': ['① 측면 조작부 참고 (절차 1)',
                                                                                        '② 상단 덮개 위치 확인 (절차 3)'],
                                                                              'col': 0},
                                                                      'near': '① 측면 조작부 참고 (절차 1) / ② 상단 덮개 위치 확인 '
                                                                              '(절차 3)'},
                                                                     {'id': '901b2c943fef',
                                                                      'w': 911,
                                                                      'h': 618,
                                                                      'alt': '',
                                                                      'row': {'header': [],
                                                                              'cells': ['① 측면 조작부 참고 (절차 1)',
                                                                                        '② 상단 덮개 위치 확인 (절차 3)'],
                                                                              'col': 1},
                                                                      'near': '① 측면 조작부 참고 (절차 1) / ② 상단 덮개 위치 확인 '
                                                                              '(절차 3)'},
                                                                     {'id': '2401f129dd5d',
                                                                      'w': 949,
                                                                      'h': 625,
                                                                      'alt': '',
                                                                      'row': {'header': ['① 측면 조작부 참고 (절차 1)',
                                                                                         '② 상단 덮개 위치 확인 (절차 3)'],
                                                                              'cells': ['③ 육각렌치로 고정 볼트 풀기 (절차 4)',
                                                                                        '④ 고정 볼트 분해 중 기기 지지 (절차 '
                                                                                        '4)'],
                                                                              'col': 0},
                                                                      'near': '③ 육각렌치로 고정 볼트 풀기 (절차 4) / ④ 고정 볼트 '
                                                                              '분해 중 기기 지지 (절차 4)'},
                                                                     {'id': '9df0392e52ef',
                                                                      'w': 914,
                                                                      'h': 598,
                                                                      'alt': '',
                                                                      'row': {'header': ['① 측면 조작부 참고 (절차 1)',
                                                                                         '② 상단 덮개 위치 확인 (절차 3)'],
                                                                              'cells': ['③ 육각렌치로 고정 볼트 풀기 (절차 4)',
                                                                                        '④ 고정 볼트 분해 중 기기 지지 (절차 '
                                                                                        '4)'],
                                                                              'col': 1},
                                                                      'near': '③ 육각렌치로 고정 볼트 풀기 (절차 4) / ④ 고정 볼트 '
                                                                              '분해 중 기기 지지 (절차 4)'},
                                                                     {'id': 'd9e78b1e9e4f',
                                                                      'w': 927,
                                                                      'h': 608,
                                                                      'alt': '',
                                                                      'row': {'header': ['① 측면 조작부 참고 (절차 1)',
                                                                                         '② 상단 덮개 위치 확인 (절차 3)'],
                                                                              'cells': ['⑤ 탬퍼 베이스 분리 부위 (절차 5)',
                                                                                        ''],
                                                                              'col': 0},
                                                                      'near': '⑤ 탬퍼 베이스 분리 부위 (절차 5)'}],
                                                          'chars': 107,
                                                          'hash': '515f3146c8e8',
                                                          'kind': '기준표'},
                                                         {'no': '5.2.2',
                                                          'title': '청소 작업 절차 [SOP]',
                                                          'level': 3,
                                                          'paragraphs': [],
                                                          'tables': [{'header': ['단계', '수행 내용 및 확인 사항'],
                                                                      'rows': [['1',
                                                                                '영업 종료 후 SET 버튼을 눌러 탬퍼를 청소 위치까지 '
                                                                                '내린다.'],
                                                                               ['2', '기기 전원을 끄고 전원 플러그를 분리한다.'],
                                                                               ['3', '기기 상단 덮개를 분리한다.'],
                                                                               ['4',
                                                                                '육각렌치를 반시계 방향으로 돌려 탬퍼 고정 볼트를 풀고 '
                                                                                '분리한다.'],
                                                                               ['5',
                                                                                '탬퍼를 체결 방향과 반대 방향으로 돌려 분리한다. 회전 '
                                                                                '방향은 설치 모델을 확인한다.'],
                                                                               ['6',
                                                                                '청소 솔과 마른 행주로 분리한 탬퍼의 커피 가루와 오염물을 '
                                                                                '제거한다.'],
                                                                               ['7',
                                                                                '청소 솔과 마른 행주로 탬퍼 장착부 내부에 쌓인 커피 '
                                                                                '가루를 제거한다.'],
                                                                               ['8',
                                                                                '청소 솔로 포터필터 감지 센서와 삽입 공간의 커피 가루를 '
                                                                                '제거한다.'],
                                                                               ['9',
                                                                                '탬퍼를 원래 체결 방향으로 돌려 장착한다. 무리한 힘으로 '
                                                                                '조이지 않는다.'],
                                                                               ['10',
                                                                                '고정 볼트를 끼우고 육각렌치를 시계 방향으로 돌려 '
                                                                                '고정한다.'],
                                                                               ['11',
                                                                                '상단 덮개를 장착하고 전원을 연결한 후 SET 버튼을 눌러 '
                                                                                '탬퍼를 원래 위치로 복귀시킨다.'],
                                                                               ['12',
                                                                                '기기 전원을 끄고 기기 외부, 하단 및 설치된 바닥의 커피 '
                                                                                '가루를 제거한다.'],
                                                                               ['13',
                                                                                '탬퍼 체결 상태, 감지 센서의 청결 상태 및 주변에 커피 '
                                                                                '가루가 남아 있지 않은지 확인한다.']]}],
                                                          'images': 0,
                                                          'photos': [],
                                                          'chars': 518,
                                                          'hash': 'c0342e883c63',
                                                          'kind': '단계표'},
                                                         {'no': '6',
                                                          'title': '완료 확인',
                                                          'level': 1,
                                                          'paragraphs': [],
                                                          'tables': [{'header': ['확인 항목', '완료 기준'],
                                                                      'rows': [['탬퍼 및 장착부',
                                                                                '커피 가루와 오염물이 제거되고 탬퍼가 정상 장착된 상태'],
                                                                               ['고정 볼트·덮개',
                                                                                '고정 볼트가 체결되고 상단 덮개가 원래 위치에 장착된 '
                                                                                '상태'],
                                                                               ['감지 센서·삽입 공간',
                                                                                '커피 가루 및 이물질이 제거된 상태'],
                                                                               ['탬퍼 복귀',
                                                                                '청소 모드 종료 후 탬퍼가 원래 위치로 복귀한 상태'],
                                                                               ['기기 외부 및 하단',
                                                                                '기기 주변과 설치된 바닥에 커피 가루가 남아 있지 않은 '
                                                                                '상태']]}],
                                                          'images': 0,
                                                          'photos': [],
                                                          'chars': 194,
                                                          'hash': 'd769f37c7274',
                                                          'kind': '기준표'},
                                                         {'no': '7',
                                                          'title': '이상 발생 시 조치',
                                                          'level': 1,
                                                          'paragraphs': ['고정 볼트 또는 탬퍼 장착 불량, 탬퍼 복귀 불량, 감지 센서 이상 등 '
                                                                         '발견 시 사용을 중단하고 메인 바리스타에게 보고한다. 임의로 추가 '
                                                                         '분해하거나 작동하지 않는다.'],
                                                          'tables': [],
                                                          'images': 0,
                                                          'photos': [],
                                                          'chars': 92,
                                                          'hash': 'c0dcbc07f0ca',
                                                          'kind': '서술'},
                                                         {'no': '8',
                                                          'title': '청소 시 주의사항',
                                                          'level': 1,
                                                          'paragraphs': ['탬퍼를 청소 위치로 내릴 때 손을 삽입 공간에 넣지 않는다. 분해 '
                                                                         '작업은 기기 전원 차단 및 플러그 분리 후 수행한다. 탬퍼 청소에는 '
                                                                         '마른 행주만 사용하며 전기부·조작부에 물을 직접 분사하지 않는다. '
                                                                         '탬퍼의 회전 방향은 설치 모델의 매뉴얼과 실제 체결 구조를 확인하고, '
                                                                         '무리한 힘을 가하지 않는다.'],
                                                          'tables': [],
                                                          'images': 0,
                                                          'photos': [],
                                                          'chars': 166,
                                                          'hash': '6d07e2165ba5',
                                                          'kind': '서술'}],
                                            'lessonPhotos': [{'cite': ['yeongdo-doc-puqpress', '5.2.1'],
                                                              'n': 1,
                                                              'caption': '5.2.1 청소 단계 사진 안내 (1/5)',
                                                              'wide': False},
                                                             {'cite': ['yeongdo-doc-puqpress', '5.2.1'],
                                                              'n': 2,
                                                              'caption': '5.2.1 청소 단계 사진 안내 (2/5)',
                                                              'wide': False},
                                                             {'cite': ['yeongdo-doc-puqpress', '5.2.1'],
                                                              'n': 3,
                                                              'caption': '5.2.1 청소 단계 사진 안내 (3/5)',
                                                              'wide': False},
                                                             {'cite': ['yeongdo-doc-puqpress', '5.2.1'],
                                                              'n': 4,
                                                              'caption': '5.2.1 청소 단계 사진 안내 (4/5)',
                                                              'wide': False},
                                                             {'cite': ['yeongdo-doc-puqpress', '5.2.1'],
                                                              'n': 5,
                                                              'caption': '5.2.1 청소 단계 사진 안내 (5/5)',
                                                              'wide': False}],
                                            'photoAssets': [{'src': 'v1_photos/ed75a4de961d.jpg',
                                                             'caption': '5.2.1 청소 단계 사진 안내 (1/5)',
                                                             'cite': 'yeongdo-doc-puqpress|5.2.1',
                                                             'n': 1,
                                                             'hideCaption': False,
                                                             'row': None,
                                                             'wide': False},
                                                            {'src': 'v1_photos/901b2c943fef.jpg',
                                                             'caption': '5.2.1 청소 단계 사진 안내 (2/5)',
                                                             'cite': 'yeongdo-doc-puqpress|5.2.1',
                                                             'n': 2,
                                                             'hideCaption': False,
                                                             'row': None,
                                                             'wide': False},
                                                            {'src': 'v1_photos/2401f129dd5d.jpg',
                                                             'caption': '5.2.1 청소 단계 사진 안내 (3/5)',
                                                             'cite': 'yeongdo-doc-puqpress|5.2.1',
                                                             'n': 3,
                                                             'hideCaption': False,
                                                             'row': None,
                                                             'wide': False},
                                                            {'src': 'v1_photos/9df0392e52ef.jpg',
                                                             'caption': '5.2.1 청소 단계 사진 안내 (4/5)',
                                                             'cite': 'yeongdo-doc-puqpress|5.2.1',
                                                             'n': 4,
                                                             'hideCaption': False,
                                                             'row': None,
                                                             'wide': False},
                                                            {'src': 'v1_photos/d9e78b1e9e4f.jpg',
                                                             'caption': '5.2.1 청소 단계 사진 안내 (5/5)',
                                                             'cite': 'yeongdo-doc-puqpress|5.2.1',
                                                             'n': 5,
                                                             'hideCaption': False,
                                                             'row': None,
                                                             'wide': False}]}],
                       'checkMetadata': ['teacherBranch'],
                       'completionMetadata': ['completedBranch']}),
 'marine-space': ('kp-2026-12-03-common-source-marine-space',
                  3,
                  [0, None, None],
                  {'checkBasis': 'trainer-2026-10-30',
                   'markNew': True,
                   'previousTitle': '매장 공간·직원 공간·창고 위치 확인',
                   'previousChecks': ['교육 담당자와 매장 구역과 직원 공간의 위치·이용 기준을 확인한다.',
                                      '창고 위치와 보관 품목을 구분하고 필요한 비품을 찾는다.',
                                      '주요 시설과 스위치 위치를 확인하고 조작 절차가 필요한 원본을 찾는다.'],
                   'previousSources': [{'document': {'id': 'marine-doc-space',
                                                     'folder': 'ST-003_마린시티점/입사·근무 준비',
                                                     'file': '마린시티점_매장_공간_안내_261115_GUI_보관위치수정.docx',
                                                     'revised': '2026-11-07',
                                                     'sha1': '42450e7ce00dc85dbecc0da4ca4cdd5e1f4e44ca',
                                                     'folderKey': 'QDIwMDEwMDAwMDA1NDg5MDN8MzQ3MjYxMzgwMzc1NDI3NzM4NXxEfDA',
                                                     'basis': '드라이브 원본·docs-check 확인 2026-11-25 · 채수민 마린시티점 교육 구성 '
                                                              '승인 2026-11-26'},
                                        'sections': [{'no': '3',
                                                      'title': '매장 공간 구성',
                                                      'level': 1,
                                                      'paragraphs': ['마린시티점의 주요 고객 공간은 라운지 1·2·3과 바·백바로 구성됩니다. '
                                                                     '라운지 1에는 좌석과 앞치마 보관방, 라운지 2·3에는 좌석과 정수기가 '
                                                                     '있습니다. 공간 배치도는 아래 이미지를 참고합니다.'],
                                                      'tables': [],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 109,
                                                      'hash': 'dcb521b65e8c',
                                                      'kind': '서술'},
                                                     {'no': '3.1',
                                                      'title': '구역별 주요 위치',
                                                      'level': 2,
                                                      'paragraphs': [],
                                                      'tables': [{'header': ['구역', '주요 공간 및 시설'],
                                                                  'rows': [['라운지 1', '좌석 공간, 앞치마 보관방'],
                                                                           ['라운지 2', '좌석 공간, 정수기'],
                                                                           ['라운지 3', '좌석 공간, 정수기'],
                                                                           ['바', '홀 조명 스위치, 음료 제조·제공'],
                                                                           ['백바', '베이커리실, 재료 제조·보관, 구급상자(백바 수납장)'],
                                                                           ['야외', '정원, 못난이창고']]}],
                                                      'images': 1,
                                                      'photos': [{'id': '810756a5f87e',
                                                                  'w': 1536,
                                                                  'h': 876,
                                                                  'alt': '',
                                                                  'near': '3.1 구역별 주요 위치'}],
                                                      'chars': 122,
                                                      'hash': '659d56b9ca94',
                                                      'kind': '기준표'},
                                                     {'no': '3.2',
                                                      'title': '직원 공간',
                                                      'level': 2,
                                                      'paragraphs': ['출근 준비와 개인 소지품 보관은 직원 휴게공간(포세이돈 102동 '
                                                                     '1005호)에서 진행합니다. 의류는 휴게공간 내 옷방에 보관하며, 매장 도착 '
                                                                     '후 라운지 1 앞치마 보관방에서 앞치마를 착용합니다.',
                                                                     '사진 · 포세이돈 직원 휴게공간 내 옷방'],
                                                      'tables': [{'header': ['공간', '위치', '알아둘 내용'],
                                                                  'rows': [['직원 휴게공간',
                                                                            '포세이돈 102동 1005호',
                                                                            '출근 준비, 개인 소지품·의류 보관(옷방 및 개인 보관함)'],
                                                                           ['앞치마 보관',
                                                                            '라운지 1',
                                                                            '매장 도착 후 라운지 1 앞치마 보관방에서 착용']]}],
                                                      'images': 1,
                                                      'photos': [{'id': 'f8d61df955e4',
                                                                  'w': 1152,
                                                                  'h': 1536,
                                                                  'alt': '',
                                                                  'near': '사진 · 포세이돈 직원 휴게공간 내 옷방'}],
                                                      'chars': 231,
                                                      'hash': '694679f42aac',
                                                      'kind': '기준표'},
                                                     {'no': '4.1',
                                                      'title': '창고 위치 및 출입 안내',
                                                      'level': 2,
                                                      'paragraphs': ['창고 출입 방법 및 비밀번호는 메인바리스타에게 문의합니다.'],
                                                      'tables': [{'header': ['창고명', '동·층·위치'],
                                                                  'rows': [['포세이돈 비품방', '포세이돈 101동 지하 1층'],
                                                                           ['매장 창고 1·2', '화장실 방향 복도에 나란히 위치'],
                                                                           ['개인 소지품 보관공간',
                                                                            '포세이돈 직원 휴게공간 내 옷방·개인 보관함'],
                                                                           ['상품·원두 보관공간',
                                                                            '리테일 수납장(초과분은 포세이돈 지하 1층에 박스째 보관)'],
                                                                           ['못난이 창고', '소식지·난로 연료만 보관']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 186,
                                                      'hash': '7f5424082286',
                                                      'kind': '기준표'},
                                                     {'no': '4.2.1',
                                                      'title': '포세이돈 비품방 — 매장 비품',
                                                      'level': 3,
                                                      'paragraphs': [],
                                                      'tables': [{'header': ['구분', '보관 품목'],
                                                                  'rows': [['일회용 컵·리드', '종이컵, 리드'],
                                                                           ['서비스·포장 비품',
                                                                            '냅킨, 캐리어, 쇼핑백, 베이커리 포장용기, 일회용 포크'],
                                                                           ['위생·매장 비품',
                                                                            '[확인 필요: 위생·매장 비품의 상세 품목]'],
                                                                           ['기타', '[확인 필요: 기타 비품의 상세 품목]']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 117,
                                                      'hash': 'c0ae70b22f98',
                                                      'kind': '기준표'},
                                                     {'no': '4.2.2',
                                                      'title': '매장 창고 1·2',
                                                      'level': 3,
                                                      'paragraphs': [],
                                                      'tables': [{'header': ['구분', '보관 품목'],
                                                                  'rows': [['식재료', '매장 창고 1·2: 우유, 바닐라빈, 주스, 과일'],
                                                                           ['기타 비품',
                                                                            '[확인 필요: 매장 창고 1·2의 기타 보관 품목]']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 70,
                                                      'hash': '8094153c33ad',
                                                      'kind': '기준표'},
                                                     {'no': '4.2.3',
                                                      'title': '직원 개인 물품 보관공간',
                                                      'level': 3,
                                                      'paragraphs': [],
                                                      'tables': [{'header': ['구분', '보관 품목'],
                                                                  'rows': [['의류', '포세이돈 직원 휴게공간 내 옷방'],
                                                                           ['개인 소지품', '포세이돈 직원 휴게공간 내 개인 보관함'],
                                                                           ['구급 용품', '백바 수납장: 구급상자']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 70,
                                                      'hash': 'c17127fe2b1c',
                                                      'kind': '기준표'},
                                                     {'no': '4.2.4',
                                                      'title': '상품·원두 보관공간',
                                                      'level': 3,
                                                      'paragraphs': [],
                                                      'tables': [{'header': ['구분', '보관 품목'],
                                                                  'rows': [['판매 상품',
                                                                            '리테일 수납장에 보관합니다. 초과분은 포세이돈 지하 1층에 박스째 '
                                                                            '보관합니다.'],
                                                                           ['원두',
                                                                            '리테일 수납장에 보관합니다. 초과분은 포세이돈 지하 1층에 박스째 '
                                                                            '보관합니다.'],
                                                                           ['베이스 재료',
                                                                            '매장 창고 1·2: 우유, 바닐라빈, 주스, 과일'],
                                                                           ['여분 베이스',
                                                                            '[확인 필요: 여분 베이스 보관 품목·위치]']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 163,
                                                      'hash': '91b2bd066ab6',
                                                      'kind': '기준표'},
                                                     {'no': '4.3',
                                                      'title': '오늘의 커피 원두 보관 기준',
                                                      'level': 2,
                                                      'paragraphs': ['[이미지 확인 필요: 마린시티점 현장 위치 사진]',
                                                                     '주 단위로 미리 공개되는 「오늘의 커피 라인업 게시판」에 맞춰 원두 보관 랙을 '
                                                                     '채웁니다.',
                                                                     '남은 수량은 원두 보관 랙 최상단에 보관하며, 로스팅 날짜가 빠른 원두부터 '
                                                                     '사용합니다(FIFO·선입선출).',
                                                                     '핸드드립 라인업·웰컴드링크용 우선순위 원두는 네이버웍스 노트로 확인한 뒤 '
                                                                     '사용합니다. 소진되면 최상단의 재고를 확인합니다.',
                                                                     '[이미지 확인 필요: 마린시티점 오늘의 커피 원두 보관 위치]'],
                                                      'tables': [{'header': ['구분', '최소 보관 수량'],
                                                                  'rows': [['월~목',
                                                                            '[확인 필요: 마린시티점 오늘의 커피 원두 최소 보관 수량]'],
                                                                           ['금~일',
                                                                            '[확인 필요: 마린시티점 오늘의 커피 원두 최소 보관 '
                                                                            '수량]']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 319,
                                                      'hash': '12871e0c7cf6',
                                                      'kind': '서술+표'},
                                                     {'no': '5',
                                                      'title': '시설 및 스위치 위치',
                                                      'level': 1,
                                                      'paragraphs': ['※ 관련 SOP: 시설 조작 방법은 「시설 조작 및 관리」를 참고합니다.'],
                                                      'tables': [],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 40,
                                                      'hash': 'f8c3f024c0a3',
                                                      'kind': '서술'},
                                                     {'no': '5.1',
                                                      'title': '정수기 위치',
                                                      'level': 2,
                                                      'paragraphs': [],
                                                      'tables': [{'header': ['시설', '위치'],
                                                                  'rows': [['라운지 2 정수기', '라운지 2'],
                                                                           ['라운지 3 정수기', '라운지 3']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 32,
                                                      'hash': 'a4ad004ea7a0',
                                                      'kind': '기준표'},
                                                     {'no': '5.2',
                                                      'title': '조명 및 스위치 위치',
                                                      'level': 2,
                                                      'paragraphs': ['※ 참고사항 — 투광기: 야간 작업 시에만 사용하며, 평상시에는 사용하지 '
                                                                     '않음.',
                                                                     '※ 참고사항 — 야외 조명: 해지는 시간에 따라 자동으로 조절됩니다. 수동 '
                                                                     '조작이 필요한 경우 아이패드 속 [4remote BT] 어플로 조절합니다.\n'
                                                                     '※ 참고사항 — 매장 조명: 포스 뒤쪽 벽 수납장 안 스위치를 사용합니다.'],
                                                      'tables': [{'header': ['시설', '매장 조명', '야외 조명'],
                                                                  'rows': [['시설 위치', '매장 내부', '야외 공간'],
                                                                           ['스위치 위치',
                                                                            '포스 뒤쪽 벽 수납장 안 스위치',
                                                                            '아이패드 속 [4remote BT] 어플'],
                                                                           ['위치 사진',
                                                                            '[이미지 확인 필요]',
                                                                            '[이미지 확인 필요]']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 267,
                                                      'hash': 'bb701ce1b113',
                                                      'kind': '기준표'},
                                                     {'no': '5.3',
                                                      'title': '정원 관수 시설 및 관리',
                                                      'level': 2,
                                                      'paragraphs': [],
                                                      'tables': [{'header': ['구분', '안내 기준'],
                                                                  'rows': [['관수 시스템',
                                                                            '상품방에 위치한 자동 관수 시스템은 관리 업체가 운영합니다.'],
                                                                           ['정원 관리', '그린 트레이더 업체에서 비정기적으로 관리합니다.'],
                                                                           ['직원 안내',
                                                                            '바리스타팀은 관리 주체와 시설 위치를 참고하며, 직접 조작 업무는 '
                                                                            '수행하지 않습니다.']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 129,
                                                      'hash': 'bd52a1123485',
                                                      'kind': '기준표'},
                                                     {'no': '5.4',
                                                      'title': '기타 비품 및 설비 위치',
                                                      'level': 2,
                                                      'paragraphs': ['[이미지 확인 필요: 마린시티점 현장 위치 사진]'],
                                                      'tables': [{'header': ['비품·설비', '위치'],
                                                                  'rows': [['구급상자', '백바 수납장'],
                                                                           ['담요 수납장', '[확인 필요: 마린시티점 비품·설비 위치]'],
                                                                           ['세탁기·건조기', '[확인 필요: 마린시티점 비품·설비 위치]'],
                                                                           ['발매트·빗물제거기·우산꽂이',
                                                                            '[확인 필요: 마린시티점 비품·설비 위치]'],
                                                                           ['정문 자동문',
                                                                            '정문 1개 설치 [확인 필요: 제어장치 위치 및 조작 '
                                                                            '방법]']]}],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 179,
                                                      'hash': '891e53b2b707',
                                                      'kind': '기준표'},
                                                     {'no': '',
                                                      'title': '관수 시설 위치 및 관리 주체 안내',
                                                      'level': 1,
                                                      'paragraphs': ['[이미지 확인 필요: 마린시티점 공간 배치도]'],
                                                      'tables': [],
                                                      'images': 0,
                                                      'photos': [],
                                                      'chars': 25,
                                                      'hash': '40b69df4565a',
                                                      'kind': '서술'}],
                                        'lessonPhotos': [{'cite': ['marine-doc-space', '3.1'],
                                                          'n': 1,
                                                          'caption': '3.1 구역별 주요 위치',
                                                          'wide': False},
                                                         {'cite': ['marine-doc-space', '3.2'],
                                                          'n': 1,
                                                          'caption': '사진 · 포세이돈 직원 휴게공간 내 옷방',
                                                          'wide': False}]}],
                   'checkMetadata': ['teacherBranch'],
                   'completionMetadata': ['completedBranch']}),
 'marine-facilities': ('kp-2026-12-03-common-source-marine-facilities',
                       1,
                       [None],
                       {'checkBasis': 'trainer-2026-10-30',
                        'markNew': True,
                        'previousTitle': '정원·실내 조명 조작',
                        'previousChecks': ['정원과 실내 조명 위치를 확인하고 전원을 조작한다.'],
                        'previousSources': [{'document': {'id': 'marine-doc-facilities',
                                                          'folder': 'ST-003_마린시티점/입사·근무 준비',
                                                          'file': '마린시티점 시설 조작 및 관리 SOP.docx',
                                                          'revised': '2026-11-17',
                                                          'sha1': 'a7d78a735c4454f7628926674248f03c7dbe84e7',
                                                          'folderKey': 'QDIwMDEwMDAwMDA1NDg5MDN8MzQ3MjYxMzgwMzc1NDI3NzM4NXxEfDA',
                                                          'basis': '드라이브 원본·docs-check 확인 2026-11-25 · 채수민 마린시티점 '
                                                                   '교육 구성 승인 2026-11-26'},
                                             'sections': [{'no': '5.1',
                                                           'title': '정원(야외) 조명',
                                                           'level': 2,
                                                           'paragraphs': ['평상시에는 해지는 시간에 따라 야외 조명이 자동으로 조절됩니다. 비가 '
                                                                          '오거나 흐린 날에는 「수목등 그룹」을 켭니다. 수동 조작이 필요한 '
                                                                          '경우 아이패드의 「4remote BT」 앱을 사용합니다.',
                                                                          '수목등 그룹 조작 화면 (비·흐린 날 ON)',
                                                                          '[확인 필요: 수목등 그룹의 점등 종료 시점 및 앱 화면별 조작 '
                                                                          '버튼·조명 적용 범위]'],
                                                           'tables': [{'header': ['단계', '수행 내용'],
                                                                       'rows': [['1', '야외 조명이 자동으로 조절되는지 확인합니다.'],
                                                                                ['2',
                                                                                 '수동 조작이 필요하면 아이패드에서 「4remote BT」 '
                                                                                 '앱을 사용하여 조명을 조절합니다.'],
                                                                                ['3',
                                                                                 '비가 오거나 흐린 날에는 아이패드의 「4remote '
                                                                                 'BT」 앱에서 「수목등 그룹」을 선택하여 조명을 '
                                                                                 '켭니다(ON).'],
                                                                                ['4',
                                                                                 '[확인 필요: 수동 조작 종료 후 자동 제어 복귀 '
                                                                                 '방법]']]}],
                                                           'images': 1,
                                                           'photos': [{'id': 'c235e13d8970',
                                                                       'w': 714,
                                                                       'h': 952,
                                                                       'alt': '',
                                                                       'near': '수목등 그룹 조작 화면 (비·흐린 날 ON)'}],
                                                           'chars': 359,
                                                           'hash': 'd39ef23f84d0',
                                                           'kind': '단계표'},
                                                          {'no': '5.2',
                                                           'title': '실내 조명',
                                                           'level': 2,
                                                           'paragraphs': ['실내 조명은 포스 뒤쪽 벽 수납장의 스위치와 아이패드 「4remote '
                                                                          'BT」 앱을 이용하여 설정합니다. 구역별 조명 위치는 아래 배치도를 '
                                                                          '참고합니다.',
                                                                          '구역별 조명 배치도 및 실내 조명 조작 화면',
                                                                          '사진 1. 구역별 조명 배치도',
                                                                          '사진 2. 퇴근 시 OFF로 전환하는 스위치 (3번·9번·10번 빨간 '
                                                                          '테두리 표시)',
                                                                          '사진 3. 실내 조명 스위치 및 장면 조작 버튼 (오른쪽 상단 「3 '
                                                                          'night」 표시)',
                                                                          '사진 4. 매장 오픈 시 「고정(평소)」 장면 선택'],
                                                           'tables': [{'header': ['단계', '수행 내용'],
                                                                       'rows': [['1',
                                                                                 '포스 뒤쪽 벽 수납장에서 실내 조명 스위치와 구역별 조명 '
                                                                                 '배치도를 확인합니다.'],
                                                                                ['2',
                                                                                 '매장 오픈 시 아이패드 「4remote BT」 앱의 '
                                                                                 '「장면」에서 「고정(평소)」를 선택하여 조명을 '
                                                                                 '설정합니다. 「자동일과」 등 다른 장면은 사용하지 '
                                                                                 '않습니다.'],
                                                                                ['3',
                                                                                 '퇴근 시 포스 뒤쪽 벽 수납장의 「3 night」 버튼을 '
                                                                                 '눌러 야간 설정으로 전환합니다.'],
                                                                                ['4',
                                                                                 '퇴근 시 포스 뒤쪽 벽 수납장의 3번(L1), '
                                                                                 '9번(L2·BAR), 10번(L3) 스위치를 OFF로 '
                                                                                 '전환합니다.'],
                                                                                ['5',
                                                                                 '퇴근 시 지정된 조명이 소등되었는지 확인합니다.']]}],
                                                           'images': 4,
                                                           'photos': [{'id': 'f301ea736f5f',
                                                                       'w': 1536,
                                                                       'h': 2048,
                                                                       'alt': '',
                                                                       'near': '사진 1. 구역별 조명 배치도'},
                                                                      {'id': '4d65c547f489',
                                                                       'w': 1536,
                                                                       'h': 2048,
                                                                       'alt': '',
                                                                       'near': '사진 2. 퇴근 시 OFF로 전환하는 스위치 '
                                                                               '(3번·9번·10번 빨간 테두리 표시)'},
                                                                      {'id': '26f4f07d6e63',
                                                                       'w': 1166,
                                                                       'h': 726,
                                                                       'alt': '',
                                                                       'near': '사진 3. 실내 조명 스위치 및 장면 조작 버튼 (오른쪽 '
                                                                               '상단 「3 night」 표시)'},
                                                                      {'id': '489b6a9ba8d8',
                                                                       'w': 712,
                                                                       'h': 1534,
                                                                       'alt': '',
                                                                       'near': '사진 4. 매장 오픈 시 「고정(평소)」 장면 선택'}],
                                                           'chars': 525,
                                                           'hash': '5124efa56cab',
                                                           'kind': '단계표'}],
                                             'lessonPhotos': [{'cite': ['marine-doc-facilities', '5.1'],
                                                               'n': 1,
                                                               'caption': '수목등 그룹 조작 화면 (비·흐린 날 ON)',
                                                               'wide': False},
                                                              {'cite': ['marine-doc-facilities', '5.2'],
                                                               'n': 1,
                                                               'caption': '사진 1. 구역별 조명 배치도',
                                                               'wide': False},
                                                              {'cite': ['marine-doc-facilities', '5.2'],
                                                               'n': 2,
                                                               'caption': '사진 2. 퇴근 시 OFF로 전환하는 스위치 (3번·9번·10번 빨간 '
                                                                          '테두리 표시)',
                                                               'wide': False},
                                                              {'cite': ['marine-doc-facilities', '5.2'],
                                                               'n': 3,
                                                               'caption': '사진 3. 실내 조명 스위치 및 장면 조작 버튼 (오른쪽 상단 「3 '
                                                                          'night」 표시)',
                                                               'wide': False},
                                                              {'cite': ['marine-doc-facilities', '5.2'],
                                                               'n': 4,
                                                               'caption': '사진 4. 매장 오픈 시 「고정(평소)」 장면 선택',
                                                               'wide': False}]}],
                        'checkMetadata': ['teacherBranch'],
                        'completionMetadata': ['completedBranch']}),
 'marine-automatic-door': ('kp-2026-12-03-common-source-marine-automatic-door',
                           1,
                           [None],
                           {'checkBasis': 'trainer-2026-10-30',
                            'markNew': True,
                            'previousTitle': '정문 자동문 확인',
                            'previousChecks': ['정문 자동문의 작동 기준을 확인한다.'],
                            'previousSources': [{'document': {'id': 'marine-doc-facilities',
                                                              'folder': 'ST-003_마린시티점/입사·근무 준비',
                                                              'file': '마린시티점 시설 조작 및 관리 SOP.docx',
                                                              'revised': '2026-11-17',
                                                              'sha1': 'a7d78a735c4454f7628926674248f03c7dbe84e7',
                                                              'folderKey': 'QDIwMDEwMDAwMDA1NDg5MDN8MzQ3MjYxMzgwMzc1NDI3NzM4NXxEfDA',
                                                              'basis': '드라이브 원본·docs-check 확인 2026-11-25 · 채수민 '
                                                                       '마린시티점 교육 구성 승인 2026-11-26'},
                                                 'sections': [{'no': '5.3',
                                                               'title': '정문 자동문',
                                                               'level': 2,
                                                               'paragraphs': ['마린시티점 자동문은 정문에 1개만 설치되어 있습니다. 본점의 '
                                                                              '자동문 리모컨·비상 조작 방법은 확인되지 않았으므로 적용하지 '
                                                                              '않습니다.',
                                                                              '주의사항: 현장 조작 방법이 확인되기 전에는 제어장치나 내부 '
                                                                              '장치를 임의로 조작하지 않습니다.',
                                                                              '[이미지 확인 필요: 정문 자동문 조작장치]'],
                                                               'tables': [{'header': ['단계', '수행 내용'],
                                                                           'rows': [['1',
                                                                                     '[확인 필요: 정문 자동문 조작장치 및 스위치 '
                                                                                     '위치]'],
                                                                                    ['2',
                                                                                     '[확인 필요: 정문 자동문 개방·고정·잠금·해제 '
                                                                                     '절차]'],
                                                                                    ['3',
                                                                                     '[확인 필요: 작동 이상·비상 상황 시 조치 및 '
                                                                                     '복구 기준]']]}],
                                                               'images': 0,
                                                               'photos': [],
                                                               'chars': 251,
                                                               'hash': 'd3e1c0f885e0',
                                                               'kind': '단계표'}]}],
                            'checkMetadata': ['teacherBranch'],
                            'completionMetadata': ['completedBranch']}),
 'domoheon-floor-facility': ('kp-2026-12-03-common-source-domoheon-floor-facility',
                             6,
                             [0, 1],
                             {'checkBasis': 'trainer-2026-10-30',
                              'markNew': True,
                              'previousTitle': '시설 조작·이상 보고·전화 연결 이상',
                              'previousChecks': ['조명은 오픈 때 켜고 마감 때 끄며 타이머는 바꾸지 않는다. 폴딩도어는 안전한 위치를 잡고 움직여 밀착 후 '
                                                 '잠근다. 출입 카드 3개는 포스 돈통 아래 보관함에 두고, 분실 시 바로 보고한다.',
                                                 '정수기는 픽업대 옆, 구급함은 백바, 담요는 바 정수기 아래 수납함에 있다. 시설 이상은 메인 바리스타에게 먼저 '
                                                 '보고한다.',
                                                 '「09 시스템정보 → 1 무선랜 정보」에서 연결된 네트워크를 확인하고, 손님용 와이파이에 붙어 있으면 전용 '
                                                 '무선랜으로 바꾼다.',
                                                 '「08 환경설정 → 1 무선랜 설정 → 2 무선랜 검색」에서 전용 무선랜을 연결 기준과 대조해 선택·연결한다. '
                                                 '식별 정보가 확인되지 않으면 메인 바리스타에게 먼저 확인한다.',
                                                 '연결 상태를 다시 확인하고 통화 시험을 한다. 안 되면 전화기 재시작 → 처음부터 다시 → 공유기 재부팅 순으로 '
                                                 '조치한다.',
                                                 '「설정값 초기화」는 누르지 않는다. 해결되지 않으면 메인 바리스타에게 알리고 증상을 네이버웍스에 남긴다.'],
                              'previousSources': [{'document': {'id': 'domoheon-doc-phone',
                                                                'folder': 'ST-005_도모헌점/도모헌점_장비·기기 관리',
                                                                'file': '도모헌점_바리스타_전화기_통화불량_조치_SOP_261111.docx',
                                                                'revised': '2026-11-11',
                                                                'sha1': '91c7f7fed9e0dbf7155501eafc1736483c35541b',
                                                                'folderKey': 'QDIwMDEwMDAwMDA1NDg5MDN8MzQ3MjYxMzgwODI3NDE5NjQ4OXxEfDA',
                                                                'basis': '드라이브 원본·docs-check 확인 2026-11-26 · 이재현 '
                                                                         '도모헌점 근거 문서 승인 2026-11-26'},
                                                   'sections': [{'no': '2',
                                                                 'title': '연결 기준',
                                                                 'level': 1,
                                                                 'paragraphs': [],
                                                                 'tables': [{'header': ['구분', '네트워크 이름', '식별 정보'],
                                                                             'rows': [['연결 대상',
                                                                                       '[확인 필요: 도모헌점 전화기 전용 무선랜 '
                                                                                       '이름]',
                                                                                       '자물쇠 아이콘 있음\n'
                                                                                       '[확인 필요: 도모헌점 채널]\n'
                                                                                       'AP MAC  [확인 필요: 도모헌점 AP '
                                                                                       'MAC 주소]'],
                                                                                      ['연결 제외\n손님용',
                                                                                       '[확인 필요: 도모헌점 손님용 무선랜 이름]\n'
                                                                                       '[확인 필요: 도모헌점 손님용 무선랜 이름]',
                                                                                       '[확인 필요: 손님용 무선랜 채널]\n'
                                                                                       '손님이 몰리면 통화 끊김 발생']]}],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 194,
                                                                 'hash': '6a31bf3b7018',
                                                                 'kind': '기준표'},
                                                                {'no': '',
                                                                 'title': '① 현재 연결된 와이파이 확인',
                                                                 'level': 1,
                                                                 'paragraphs': ['메뉴에서 「09 시스템정보 → 1 무선랜 정보」로 들어가 '
                                                                                '네트워크 이름을 확인한다. [확인 필요: 도모헌점 전화기 '
                                                                                '전용 무선랜 이름]이면 정상이다. [확인 필요: 도모헌점 '
                                                                                '손님용 무선랜 이름]로 연결되어 있으면 아래 순서대로 전용 '
                                                                                '와이파이로 변경한다.'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 140,
                                                                 'hash': '2fb978630643',
                                                                 'kind': '서술'},
                                                                {'no': '',
                                                                 'title': '② 무선랜 설정 열기',
                                                                 'level': 1,
                                                                 'paragraphs': ['메뉴에서 「08 환경설정 → 1 무선랜 설정」을 선택한다. '
                                                                                '프로파일, 무선랜 검색, 로밍설정의 세 항목이 표시된다.'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 64,
                                                                 'hash': 'c6289ee73764',
                                                                 'kind': '서술'},
                                                                {'no': '',
                                                                 'title': '③ 무선랜 검색 실행',
                                                                 'level': 1,
                                                                 'paragraphs': ['「2 무선랜 검색」을 선택하여 주변 와이파이 목록을 연다. '
                                                                                '목록이 뜨지 않거나 전용 와이파이가 보이지 않으면 오른쪽 '
                                                                                '아래의 「재검색」을 눌러 다시 찾는다.'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 86,
                                                                 'hash': 'e0d5d89176fa',
                                                                 'kind': '서술'},
                                                                {'no': '',
                                                                 'title': '④ 전화기 전용 무선랜 선택',
                                                                 'level': 1,
                                                                 'paragraphs': ['승인된 도모헌점 전화기 전용 무선랜을 선택한다. 보안 '
                                                                                '아이콘·채널·AP MAC 주소를 2. 연결 기준과 '
                                                                                '대조한다. 이름이 비슷한 손님용 와이파이는 선택하지 '
                                                                                '않는다. 식별 정보가 확인되지 않으면 메인 바리스타 또는 '
                                                                                '관리자에게 확인한 후 진행한다.'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 136,
                                                                 'hash': '6dd7f40df13c',
                                                                 'kind': '서술'},
                                                                {'no': '',
                                                                 'title': '⑤ 연결 누르기',
                                                                 'level': 1,
                                                                 'paragraphs': ['가운데 「연결」 버튼을 누른다. 저장된 비밀번호가 있으면 '
                                                                                '별도 입력 없이 연결된다. 「08 환경설정 → 1 무선랜 '
                                                                                '설정 → 1 프로파일」에서 저장된 목록을 선택해 연결해도 '
                                                                                '동일하다. [확인 필요: 도모헌점 전용 무선랜 '
                                                                                '프로파일·비밀번호 저장 여부]'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 138,
                                                                 'hash': '889816af1910',
                                                                 'kind': '서술'},
                                                                {'no': '',
                                                                 'title': '⑥ 연결 상태 재확인',
                                                                 'level': 1,
                                                                 'paragraphs': ['다시 「09 시스템정보 → 1 무선랜 정보」로 들어간다. '
                                                                                '네트워크 이름과 AP MAC 주소가 2. 연결 기준의 '
                                                                                '승인된 도모헌점 전화기 전용 무선랜 정보와 일치하는지 '
                                                                                '확인한다. 화면 왼쪽 위의 와이파이 아이콘도 켜져 있어야 '
                                                                                '한다.'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 127,
                                                                 'hash': '518684416995',
                                                                 'kind': '서술'},
                                                                {'no': '',
                                                                 'title': '⑦ 통화 테스트 및 재조치',
                                                                 'level': 1,
                                                                 'paragraphs': ['다른 전화기나 휴대폰으로 통화를 걸어 음성이 잘 들리는지 '
                                                                                '확인한다. 여전히 통화가 끊기거나 연결되지 않으면 전화기를 '
                                                                                '껐다 켠 뒤 ①부터 다시 진행한다. 그래도 해결되지 않으면 '
                                                                                '공유기(AP) 전원을 재부팅한 후 연결 상태와 통화를 다시 '
                                                                                '확인한다. [확인 필요: 도모헌점 전화기용 공유기(AP) '
                                                                                '위치·식별·재부팅 담당자·운영 영향 확인 기준] 공유기를 '
                                                                                '식별할 수 없으면 관리자에게 확인한다.'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 216,
                                                                 'hash': 'd5a5cd082df4',
                                                                 'kind': '서술'},
                                                                {'no': '4',
                                                                 'title': '주의사항',
                                                                 'level': 1,
                                                                 'paragraphs': ['「08 환경설정 → 3 설정값 초기화」는 누르지 않는다. '
                                                                                '저장된 와이파이 연결 기록이 지워져 비밀번호 없이는 다시 '
                                                                                '연결할 수 없게 된다.'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 76,
                                                                 'hash': '0292ff32f4f7',
                                                                 'kind': '서술'},
                                                                {'no': '6',
                                                                 'title': '이상 발생 시 보고 및 인계',
                                                                 'level': 1,
                                                                 'paragraphs': ['해당 SOP를 실행해도 정상 작동하지 않으면 현재 바의 '
                                                                                '메인 바리스타에게 알린다.',
                                                                                '발견 시각, 문제가 발생한 전화기, 확인된 증상을 '
                                                                                '네이버웍스로 남기고, 해결되지 않으면 관리자·QA '
                                                                                '담당자에게 인계한다. [확인 필요: 도모헌점 보고 '
                                                                                '대화방·관리자·QA 담당자]',
                                                                                '장치 설정이나 인증정보는 임의로 변경하지 않는다.'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 171,
                                                                 'hash': '41c4641f5e71',
                                                                 'kind': '서술'}],
                                                   'lessonPhotos': []},
                                                  {'document': {'id': 'domoheon-doc-space',
                                                                'folder': 'ST-005_도모헌점/입사·근무 준비',
                                                                'file': '도모헌점_매장_공간_및_시설_관리_GUI_261125.docx',
                                                                'revised': '2026-11-25',
                                                                'sha1': '87623543c8dc621a279f4e5e1dd59144d7963b92',
                                                                'folderKey': 'QDIwMDEwMDAwMDA1NDg5MDN8MzQ3MjYxMzgwODI3NDM3ODUwNXxEfDA',
                                                                'basis': '드라이브 원본·docs-check 확인 2026-11-26 · 이재현 '
                                                                         '도모헌점 근거 문서 승인 2026-11-26'},
                                                   'sections': [{'no': '5.1',
                                                                 'title': '매장·백바·창고 조명',
                                                                 'level': 2,
                                                                 'paragraphs': ['오픈 시 매장·백바·창고 조명을 켜고, 마감 시 끕니다.',
                                                                                '<바 전등 스위치>\t<백바 창고 전등 스위치>\t<백바 '
                                                                                '전등 스위치>',
                                                                                '주의 사항: 조명 타이머의 설정 시간 및 설정값은 임의로 '
                                                                                '변경하지 않습니다.'],
                                                                 'tables': [{'header': ['단계', '수행 내용'],
                                                                             'rows': [['1',
                                                                                       '오픈 시 매장·백바·창고 조명을 켭니다.'],
                                                                                      ['2',
                                                                                       '필요한 구역의 조명이 켜졌는지 확인합니다.'],
                                                                                      ['3',
                                                                                       '마감 시 매장·백바·창고 조명을 끄고 소등 '
                                                                                       '상태를 확인합니다.']]}],
                                                                 'images': 1,
                                                                 'photos': [{'id': '14fe88d77c38',
                                                                             'w': 3722,
                                                                             'h': 1000,
                                                                             'alt': '',
                                                                             'near': '오픈 시 매장·백바·창고 조명을 켜고, 마감 시 '
                                                                                     '끕니다.'}],
                                                                 'chars': 197,
                                                                 'hash': '97996f07ad69',
                                                                 'kind': '단계표'},
                                                                {'no': '5.2',
                                                                 'title': '폴딩도어',
                                                                 'level': 2,
                                                                 'paragraphs': ['매장 정문과 옆 테라스의 폴딩도어를 확인합니다. 날씨 '
                                                                                '변화에 따라 개방 여부를 결정합니다.',
                                                                                '문틀 틈새에 손가락이 끼이지 않도록 지정된 손잡이 또는 문 '
                                                                                '프레임 안쪽의 안전한 위치를 잡고 부드럽게 이동합니다. '
                                                                                '문을 완전히 밀착시킨 후 잠금 레버를 조작합니다.',
                                                                                '<올바른 파지 위치>\t<잠금 레버>',
                                                                                '<문 열기(벽쪽부터 접기)>\t<문 닫기(벽쪽부터 정렬)>',
                                                                                '주의 사항: 경첩에 충격을 가하거나 안쪽부터 억지로 접지 '
                                                                                '않습니다. 문이 수직·수평으로 정렬되지 않은 상태에서 잠금 '
                                                                                '레버를 억지로 조작하지 않습니다. 마감 시 정문과 '
                                                                                '폴딩도어의 잠금 상태를 확인합니다.'],
                                                                 'tables': [{'header': ['단계', '문 열 때 수행 내용'],
                                                                             'rows': [['1',
                                                                                       '도어 상·하단 잠금 레버를 OPEN 위치로 '
                                                                                       '돌려 해제합니다.'],
                                                                                      ['2',
                                                                                       '문을 살짝 당겨 지그재그(W 형태) 유격을 '
                                                                                       '만듭니다.'],
                                                                                      ['3',
                                                                                       '벽쪽 문부터 순서대로 접어 모읍니다.']]},
                                                                            {'header': ['단계', '문 닫을 때 수행 내용'],
                                                                             'rows': [['1',
                                                                                       '접혀 있는 문을 부드럽게 끌어당겨 지그재그 '
                                                                                       '형태로 펼칩니다.'],
                                                                                      ['2',
                                                                                       '벽쪽에 고정된 문부터 차례대로 일자로 '
                                                                                       '정렬합니다.'],
                                                                                      ['3',
                                                                                       '중앙 연결부를 마지막으로 맞추어 완전히 '
                                                                                       '닫습니다.'],
                                                                                      ['4',
                                                                                       '모든 문이 완전히 밀착된 것을 확인한 후 잠금 '
                                                                                       '레버를 LOCK 방향으로 돌립니다.']]}],
                                                                 'images': 2,
                                                                 'photos': [{'id': 'fe1f27281dae',
                                                                             'w': 3203,
                                                                             'h': 1000,
                                                                             'alt': '',
                                                                             'near': '문틀 틈새에 손가락이 끼이지 않도록 지정된 손잡이 '
                                                                                     '또는 문 프레임 안쪽의 안전한 위치를 잡고 '
                                                                                     '부드럽게 이동합니다. 문을 완전히 밀착시킨 후 '
                                                                                     '잠금 레버를 조작합니다.'},
                                                                            {'id': 'b7ecf44857d4',
                                                                             'w': 3203,
                                                                             'h': 1000,
                                                                             'alt': '',
                                                                             'near': '<올바른 파지 위치>\t<잠금 레버>'}],
                                                                 'chars': 549,
                                                                 'hash': 'f42fa4eeaed6',
                                                                 'kind': '단계표'},
                                                                {'no': '5.3',
                                                                 'title': '출입 카드·후문',
                                                                 'level': 2,
                                                                 'paragraphs': ['도모헌점 직원은 출입 카드를 사용합니다. 카드키는 모모스 '
                                                                                '출입구용 3개를 포스 돈통 아래 출입증 보관함에 보관하며, '
                                                                                '다음 오픈 담당자가 지참합니다.',
                                                                                '출입증 분실 시 직원은 관리자에게 즉시 보고합니다. '
                                                                                '관리자는 도모헌 측과 후속 조치를 논의합니다.',
                                                                                '<모모스 출입구>\t<도모헌 본관 출입구>\t<돈통 아래 '
                                                                                '출입증 보관함>',
                                                                                '주의 사항: 장치 설정은 임의로 변경하지 않습니다.'],
                                                                 'tables': [{'header': ['단계', '수행 내용'],
                                                                             'rows': [['1',
                                                                                       '오픈 시 카드키를 태그한 후 후문을 엽니다.'],
                                                                                      ['2',
                                                                                       '마감 시 후문을 잠그고 잠금 상태를 '
                                                                                       '확인합니다.'],
                                                                                      ['3',
                                                                                       '정상적으로 잠기지 않으면 메인 바리스타 또는 '
                                                                                       '관리자에게 보고합니다.']]}],
                                                                 'images': 1,
                                                                 'photos': [{'id': 'f6225bf06d6c',
                                                                             'w': 2862,
                                                                             'h': 1000,
                                                                             'alt': '',
                                                                             'near': '출입증 분실 시 직원은 관리자에게 즉시 '
                                                                                     '보고합니다. 관리자는 도모헌 측과 후속 조치를 '
                                                                                     '논의합니다.'}],
                                                                 'chars': 297,
                                                                 'hash': '6e77c8145b90',
                                                                 'kind': '단계표'},
                                                                {'no': '5.4',
                                                                 'title': '정수기 위치',
                                                                 'level': 2,
                                                                 'paragraphs': [],
                                                                 'tables': [{'header': ['시설', '위치'],
                                                                             'rows': [['삼성 비스포크 정수기', '픽업대 옆']]}],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 20,
                                                                 'hash': '46c1ac4b600c',
                                                                 'kind': '기준표'},
                                                                {'no': '5.5',
                                                                 'title': '기타 비품 및 설비 위치',
                                                                 'level': 2,
                                                                 'paragraphs': [],
                                                                 'tables': [{'header': ['비품·설비', '위치 및 보관 기준'],
                                                                             'rows': [['구급함', '백바'],
                                                                                      ['담요',
                                                                                       '바 정수기 아래 수납함(총 15개)']]}],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 41,
                                                                 'hash': '869942ee4ea1',
                                                                 'kind': '기준표'},
                                                                {'no': '6',
                                                                 'title': '시설 관리 기준 및 책임',
                                                                 'level': 1,
                                                                 'paragraphs': [],
                                                                 'tables': [{'header': ['담당', '수행 내용'],
                                                                             'rows': [['시설 조작 담당 직원',
                                                                                       '본문 절차에 따라 조작하고 사용 후 정해진 '
                                                                                       '상태로 복귀합니다.'],
                                                                                      ['함께 근무 중인 메인 바리스타',
                                                                                       '시설 이상 발생 시 담당 직원의 우선 보고를 '
                                                                                       '받습니다.'],
                                                                                      ['CL1·CL4 마감 담당자',
                                                                                       '매장 마감 정돈 및 시설 잠금 상태를 '
                                                                                       '확인합니다. 토요일에는 CL4가 CL1 업무를 '
                                                                                       '수행합니다.'],
                                                                                      ['야근 담당자',
                                                                                       '야간 행사 시 기존 마감 근무자와 동일한 '
                                                                                       '업무를 수행합니다.']]}],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 204,
                                                                 'hash': '537597c374d0',
                                                                 'kind': '기준표'},
                                                                {'no': '7',
                                                                 'title': '이상 발생 시 조치',
                                                                 'level': 1,
                                                                 'paragraphs': ['시설 조작 중 이상이 발생하면 함께 근무 중인 메인 '
                                                                                '바리스타에게 우선 보고합니다. 해결되지 않으면 관리자와 '
                                                                                '도모헌 정문 청원경찰팀으로 인계합니다.'],
                                                                 'tables': [],
                                                                 'images': 0,
                                                                 'photos': [],
                                                                 'chars': 81,
                                                                 'hash': '408791137651',
                                                                 'kind': '서술'}],
                                                   'lessonPhotos': [{'cite': ['domoheon-doc-space', '5.1'],
                                                                     'n': 1,
                                                                     'caption': '5.1 매장·백바·창고 조명',
                                                                     'wide': False},
                                                                    {'cite': ['domoheon-doc-space', '5.2'],
                                                                     'n': 1,
                                                                     'caption': '5.2 폴딩도어 (1/2)',
                                                                     'wide': False},
                                                                    {'cite': ['domoheon-doc-space', '5.2'],
                                                                     'n': 2,
                                                                     'caption': '5.2 폴딩도어 (2/2)',
                                                                     'wide': False},
                                                                    {'cite': ['domoheon-doc-space', '5.3'],
                                                                     'n': 1,
                                                                     'caption': '5.3 출입 카드·후문',
                                                                     'wide': False}]}],
                              'checkMetadata': ['teacherBranch'],
                              'completionMetadata': ['completedBranch'],
                              'preserveCompletion': True})}
for _ident, _migration in _COMMON_SOURCE_20261203_MOVES.items():
    if _ident in KP_MOVES:
        _prior = KP_MOVES[_ident]
        if len(_prior) < 4:
            _prior = (*_prior, {})
            KP_MOVES[_ident] = _prior
        _prior[3].setdefault("next", []).append(_migration)
    else:
        KP_MOVES[_ident] = _migration


def _check_moves(ident):
    move = KP_MOVES.get(ident)
    return [move, *(move[3].get('next') or [])] if move and len(move) > 3 else ([move] if move else [])

def _check_texts(l):
    kps = [k['text'] for k in l.get('keyPoints') or []]
    return kps or [c['text'] if isinstance(c, dict) else c for c in l.get('checks') or []]
if _LESSONS.exists():
    for _id, _l in json.loads(_LESSONS.read_text(encoding='utf-8')).get('lessons', {}).items():
        if _id in STEPS and _check_texts(_l):
            STEPS[_id]['checks'] = _check_texts(_l)
        if _id in STEPS and _l.get('title'):
            STEPS[_id]['title'] = _l['title']
    # 6단계 교육과정(curriculum.json)에서 새로 생긴 세션: 교육과정 파일에는 없고 교육안에만 있다. 기록 칸을 만들 수 있도록 단계 항목으로 등록한다.
    # 권장 일차는 아직 정해지지 않아(교육과정 메모) 입사 후 1~180일로 둔다.
    _CURRICULUM = Path(__file__).with_name('curriculum.json')
    if _CURRICULUM.exists():
        _all = json.loads(_LESSONS.read_text(encoding='utf-8')).get('lessons', {})
        _course_config = json.loads(_CURRICULUM.read_text(encoding='utf-8'))
        _branch_courses = {'oncheon': _course_config, **(_course_config.get('branches') or {})}
        _branch_step_ids = {}
        for _branch_id, _branch_course in _branch_courses.items():
            for _st in _branch_course.get('stages', []):
                for _u in _st['units']:
                    for _s in _u['sessions']:
                        _l = _all.get(_s['id'], {})
                        if _s['id'] not in STEPS and _check_texts(_l):
                            STEPS[_s['id']] = dict(id=_s['id'], title=_s.get('title') or _l.get('title', ''), copy=[], photos=[], note='', ref='', refs=[],
                                                   checks=_check_texts(_l),
                                                   unit='curriculum-' + _u['no'], plan=_u.get('plan') or STEPS.get(_l.get('planFrom'), {}).get('plan') or [1, 180])
                            if _l.get('planFrom'):
                                STEPS[_s['id']]['planFrom'] = _l['planFrom']
                        elif _s['id'] in STEPS and _u.get('plan'):
                            STEPS[_s['id']]['plan'] = list(_u['plan'])  # 교육과정이 단원 일정을 정했으면 그 단원의 항목도 같은 일정
            _branch_step_ids[_branch_id] = tuple(STEPS) if _branch_id == 'oncheon' else tuple(x['id'] for st in _branch_course.get('stages', []) for u in st['units'] for x in u['sessions'] if x['id'] in STEPS)
        # 목록에서 합친 교육도 기존 기록·알림의 ID와 제목을 계속 읽을 수 있게 보존한다.
        for _branch_course in _branch_courses.values():
            for _retired in _branch_course.get('retiredSessions', []):
                _l = _all[_retired['id']]
                STEPS.setdefault(_retired['id'], dict(id=_retired['id'], title=_l['title'], checks=_check_texts(_l),
                    unit='curriculum-' + _retired['unit'], plan=[1, 180], archived=True))

TESTS = {t['id']: t for t in COURSE['tests']}
# 8단계 목표는 새 배정의 기본 평가일에만 적용한다. fit()은 저장된 날짜·응시 이력을 덮어쓰지 않는다.
for _test_id, _target_field in {'making': 'makingMonth', 'brewing': 'brewingMonth', 'espresso': 'espressoMonth'}.items():
    _target_month = globals().get('_course_config', {}).get('onboardingTargets', {}).get(_target_field)
    if _target_month is not None:
        TESTS[_test_id] = dict(TESTS[_test_id], month=int(_target_month), buffer=0)


DRIVE_TICKET = '원본 문서 변경 확인'
TICKET_SEEN_SINCE = '2026-11-16'  # 11/16 이날부터 생긴 티켓만 '안 본 티켓'(빨간 점)으로 센다 — 그 전 티켓은 본 것으로


def ticket_version(r):
    """'봤다'의 기준: 티켓마다 처음 한 번(원본이 다시 바뀌면 새 티켓이 생기므로 한 티켓의 점이 다시 켜지는 일은 없다)."""
    return 'v1'


def close_synced_drive_tickets(store):
    """11/16 배포 뒤 서버가 시작할 때 한 번: 진행중 원본 변경 티켓 중 배포된 기준(source_sections.json 의 문서 sha1, manifest 의 경로)이
    티켓의 드라이브 원본(drive.sha1·drive.path)과 같아진 것을 '반영됨'으로 닫는다(동기화를 다시 누르지 않아도). → 닫은 티켓 번호 목록"""
    base = json.loads((Path(__file__).parent / 'source_sections.json').read_text(encoding='utf-8')).get('documents') or {}
    # 11/20 파일 내용(sha1)만이 아니라 위치도 같아야 반영된 것: '이동'·'새 판'은 내용이 같아도 manifest 의 폴더·파일이 드라이브 경로로 바뀌어야 닫는다
    paths = {m['id']: f"{m['folder']}/{m['file']}" for m in json.loads((Path(__file__).parent / 'source_manifest.json').read_text(encoding='utf-8')).get('documents') or []}
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        root = projects.Rooms.read(db, ROOT)
        if not root: return []
        done = []
        for r in root.get('contentRequests') or []:
            d = r.get('drive') or {}
            if req_status(r.get('status')) != '진행중': continue
            if str(d.get('docId', '')).startswith('new:'):  # 새 문서: 근거 문서로 등록(manifest 에 그 경로)되면 반영됨
                if d.get('path') in set(paths.values()):
                    r['status'] = '반영됨'
                    r['history'] = (r.get('history') or []) + [dict(at=stamp(), by='배포 자동 처리', status='반영됨', note='이 문서가 LMS 근거 문서로 등록되어 자동으로 반영됨 처리')]
                    done.append(r.get('no'))
                continue
            if d.get('parts'):  # 11/23 '나뉨': 나뉜 파일 하나하나가 같은 경로·같은 sha1 로 근거 문서에 들어 있어야 반영된 것
                by_path = {p: i for i, p in paths.items()}
                if not all((base.get(by_path.get(p.get('path'))) or {}).get('sha1') == p.get('sha1') for p in d['parts']): continue
            elif not d.get('sha1'): continue
            elif (base.get(d.get('docId')) or {}).get('sha1') != d['sha1']: continue
            elif d.get('path') and paths.get(d.get('docId')) != d['path']: continue
            r['status'] = '반영됨'
            r['history'] = (r.get('history') or []) + [dict(at=stamp(), by='배포 자동 처리', status='반영됨', note='배포된 LMS 기준이 이 티켓의 드라이브 원본과 같아 자동으로 반영됨 처리')]
            done.append(r.get('no'))
        if done:
            root['revision'] = root.get('revision', 0) + 1
            projects.Rooms.write(db, ROOT, root)
        return done


def _drive_payload(d, checked):
    """원본 변경 확인 결과(문서 1편) → 티켓의 drive 필드. 저장 한도(교육 기록 4MB)를 넘지 않게 절 본문은 4000자, 인용 절은 30곳까지."""
    cut = lambda s: s if len(s) <= 4000 else s[:4000] + '\n…(이하 생략)'
    cited = [dict(c, asis=cut(c.get('asis') or ''), tobe=cut(c.get('tobe') or ''), **({'variants': [dict(v, tobe=cut(v.get('tobe') or '')) for v in c['variants']]} if c.get('variants') else {}))
             for c in (d.get('cited') or [])[:30]]
    return dict(docId=d['id'], version=d.get('sha1') or d['status'], status=d['status'], sha1=d.get('sha1'), title=d.get('title'), folder=d.get('folder'), file=d.get('file'),
                path=d.get('path'), modified=d.get('modified'), error=d.get('error'), cited=cited, other=d.get('other') or [], added=d.get('added') or [],
                removed=d.get('removed') or [], match=d.get('match'), parts=d.get('parts'), checkedAt=checked)


def _drive_text(d):
    if d['status'] == '새 문서':
        return '(LMS 교육 근거 문서 아님)', f"새 문서: {d.get('path')}\n교육에 써야 하면 근거 문서로 등록하고 교육 내용을 정해 주세요. 교육과 관계없으면 반려해 주세요."
    lessons = sorted({(r['no'], r['title']) for c in d.get('cited') or [] for r in c.get('lessons') or []})
    tobe = f"지금 드라이브: {d.get('path') or '(찾지 못함)'} — {d['status']}"
    if d.get('parts'):
        tobe += '\n나뉜 파일: ' + ', '.join(f"{p['path']}(같은 절 {p.get('sameSections')}개)" for p in d['parts'])
    if d.get('match'):
        mt = d['match']
        tobe += f"\n이름이 바뀐 파일을 내용으로 짝지음: 절 {mt.get('baseSections')}개 중 같은 절 {mt.get('sameSections')}개·같은 제목 {mt.get('sameTitles')}개 — 같은 문서가 맞는지 확인 필요"
    if d.get('cited'):
        tobe += f"\n교육이 인용한 절 {len(d['cited'])}곳 바뀜: " + ', '.join(f"{c.get('no') or ''} {c.get('title') or ''}".strip() for c in d['cited'])
    if lessons:
        tobe += '\n영향받는 교육: ' + ', '.join(f'{n}. {t}' for n, t in lessons)
    for k, label in (('other', '인용한 부분 밖에서 바뀐 절'), ('added', '새 절'), ('removed', '없어진 절')):
        if d.get(k):
            tobe += f'\n{label}: ' + ', '.join(f'{x[0]} {x[1]}'.strip() + (f' ({x[2].rsplit("/", 1)[-1]})' if len(x) > 2 else '') for x in d[k])
    return f"기준 파일: {d.get('folder')}/{d.get('file')}", tobe


def sync_drive_tickets(store, report, by):
    """11/16 원본 변경 확인 결과 → 수정 요청 티켓('원본 문서 변경 확인', REQ-n).
    바뀐 문서(그대로·확인 실패가 아닌 것)마다 진행중 티켓 하나. 원본이 다시 바뀌면(판이 다름) 새 티켓을 만들고, 그 문서의 이전 진행중 티켓은
    '반려'(새 티켓으로 이어짐)로 닫는다 — 한 티켓의 내용은 바뀌지 않는다(11/16). 같은 판을 이미 처리했으면(반영됨·반려) 다시 만들지 않는다.
    문서가 '그대로'가 되면(배포된 기준 = 드라이브) 진행중 티켓을 '반영됨'으로 닫는다."""
    out = dict(created=[], replaced=[], closed=[])
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        root = projects.Rooms.read(db, ROOT) or Service(store).root(db)
        items = root.setdefault('contentRequests', [])
        mine = [r for r in items if (r.get('drive') or {}).get('docId')]
        for d in report.get('docs') or []:
            same = [r for r in mine if r['drive']['docId'] == d['id']]
            live = next((r for r in reversed(same) if req_status(r.get('status')) == '진행중'), None)
            if d['status'] == '그대로':
                if live:
                    live['status'] = '반영됨'
                    live['history'] = (live.get('history') or []) + [dict(at=stamp(), by='원본 확인 자동 처리', status='반영됨', note='배포된 LMS 기준이 드라이브 원본과 같아져 자동으로 반영됨 처리')]
                    out['closed'].append(live['no'])
                continue
            if d['status'] == '확인 실패':
                continue
            payload = _drive_payload(d, report.get('at') or stamp())
            asis, tobe = _drive_text(d)
            if live and live['drive'].get('version') == payload['version']:
                live['drive']['checkedAt'] = payload['checkedAt']
                continue
            if not live and any(r['drive'].get('version') == payload['version'] for r in same):
                continue  # 이 판은 이미 처리함(반영됨·반려)
            seq = int(root.get('contentRequestSeq') or 0) + 1
            if live:  # 원본이 또 바뀜: 이전 티켓은 닫고 최신 원본 기준으로 새 티켓
                live['status'] = '반려'
                live['reply'] = f'원본이 다시 바뀌어 REQ-{seq}(최신 원본 기준)로 이어서 처리'
                live['history'] = (live.get('history') or []) + [dict(at=stamp(), by=by, status='반려', note=live['reply'])]
                out['replaced'].append(live['no'])
            root['contentRequestSeq'] = seq
            folder = ' › '.join(x for x in str(d.get('folder') or '').split('/') if x)
            item = dict(id=uuid.uuid4().hex, no=f'REQ-{seq}', at=stamp(), user='system', name=by, email='',
                        target=dict(kind='doc', id=d['id'], title=(folder + ' › ' if folder else '') + str(d.get('title') or d['id'])),
                        type=DRIVE_TICKET, field=d['status'], asis=asis, tobe=tobe, note='원본 변경 확인이 자동으로 만든 요청',
                        status='진행중', history=[dict(at=stamp(), by=by, status='진행중')], drive=payload)
            items.append(item)
            mine.append(item)
            out['created'].append(item['no'])
            out.setdefault('kinds', {})[d['status']] = out.setdefault('kinds', {}).get(d['status'], 0) + 1
        # 11/20 새 문서(근거 문서가 아닌 새 docx) → 티켓. 근거 문서로 등록되면(그 파일이 근거 문서와 짝지어지면) 반영됨
        linked = {d.get('fileId') for d in report.get('docs') or [] if d.get('fileId')}
        for r in items:
            dv = r.get('drive') or {}
            if str(dv.get('docId', '')).startswith('new:') and req_status(r.get('status')) == '진행중' and dv['docId'][4:] in linked:
                r['status'] = '반영됨'
                r['history'] = (r.get('history') or []) + [dict(at=stamp(), by='원본 확인 자동 처리', status='반영됨', note='이 문서가 LMS 근거 문서로 등록되어 자동으로 반영됨 처리')]
                out['closed'].append(r['no'])
        for a in report.get('added') or []:
            key = 'new:' + str(a.get('fileId'))
            if any((r.get('drive') or {}).get('docId') == key for r in items):
                continue
            name = str(a.get('path') or '').rsplit('/', 1)[-1]
            d = dict(id=key, title=re.sub(r'\.docx$', '', name), folder=str(a.get('path') or '').rsplit('/', 1)[0], file=name, status='새 문서', sha1=None,
                     path=a.get('path'), modified=a.get('modified'))
            asis, tobe = _drive_text(d)
            seq = int(root.get('contentRequestSeq') or 0) + 1
            root['contentRequestSeq'] = seq
            folder = ' › '.join(x for x in d['folder'].split('/') if x)
            item = dict(id=uuid.uuid4().hex, no=f'REQ-{seq}', at=stamp(), user='system', name=by, email='',
                        target=dict(kind='doc', id=key, title=(folder + ' › ' if folder else '') + d['title']),
                        type=DRIVE_TICKET, field='새 문서', asis=asis, tobe=tobe, note='동기화가 찾은 새 문서',
                        status='진행중', history=[dict(at=stamp(), by=by, status='진행중')], drive=dict(_drive_payload(d, report.get('at') or stamp()), version='new'))
            items.append(item)
            out['created'].append(item['no'])
            out.setdefault('kinds', {})['새 문서'] = out.setdefault('kinds', {}).get('새 문서', 0) + 1
        if any(out.values()):
            root['contentRequests'] = items[-2000:]
            root['revision'] = root.get('revision', 0) + 1
            projects.Rooms.write(db, ROOT, root)
    return out


def close_applied_edits(store):
    """11/10 배포 뒤 서버가 시작할 때 한 번: 반영 대기(진행중) 문구 수정 티켓 중 지금 서비스 문구가 TO-BE 와 같아진 것을 '반영됨'으로 닫는다.
    (apply_edits.py 로 v1_lessons.json 에 반영·커밋·배포된 것) 문구가 다르면 그대로 둔다. → 닫은 티켓 번호 목록"""
    data = content_edit.load(Path(__file__).parent)
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        root = projects.Rooms.read(db, ROOT)
        if not root: return []
        done = []
        for r in root.get('contentRequests') or []:
            e = r.get('edit')
            if not e or req_status(r.get('status')) != '진행중': continue
            try: text, _ = content_edit.current(data, (r.get('target') or {}).get('id'), e.get('part'), e.get('index'))
            except ValueError: continue
            if text.strip() != str(r.get('tobe') or '').strip(): continue
            r['status'] = '반영됨'
            r['history'] = (r.get('history') or []) + [dict(at=stamp(), by='배포 자동 처리', status='반영됨', note='배포된 서비스 문구가 TO-BE 와 같아 자동으로 반영됨 처리')]
            done.append(r.get('no'))
        if done:
            root['revision'] = root.get('revision', 0) + 1
            projects.Rooms.write(db, ROOT, root)
        return done
# 처음 LMS관리자(admin) 이메일(소문자). Render 환경변수 LMS_ADMIN_EMAILS(쉼표 구분)로도 더할 수 있다. 화면에서 지울 수 없다
LMS_ADMIN_SEED = ['jaehyun.eddy.lee@momos.co.kr']
LMS_LEVELS = ('admin',)  # 11/02: LMS관리자 = admin 하나. 다른 admin 지정·해제와 보낸 의견 보기(예전 'mentor' 지정은 무시)
QUESTIONS = {q['id']: q for q in COURSE['bank']}
SYSTEM_REVIEWS = json.loads(Path(__file__).with_name('onboarding_reviews.json').read_text(encoding='utf-8'))
ACTION_NAMES = {'content.log':'티켓 ↔ 반영 기록 연결','content.reply':'처리 메모 수정·삭제','feedback.comment':'의견 댓글','feedback.answer':'의견 답변 상태','feedback.link':'의견 ↔ 티켓 연결','content.request':'콘텐츠 수정 요청','content.status':'수정 요청 처리','content.delete':'수정 요청 삭제','step.mark':'관리자 교육 체크','step.close':'관리자 교육 완료','step.reopen':'교육 완료 취소','feedback.send':'의견 보내기','lms.admin':'LMS관리자 변경','step.start':'실습 시작','step.self':'직원 실습 체크','step.request':'교육자 확인 요청',
                'step.teacher':'교육자 항목 확인','step.complete':'실습 확인 완료','step.retry':'새 시도 · 재실습',
                'step.memo':'실습 메모 저장','schedule.reason':'일정 지연 사유 기록','plan.save':'개별 실습 예정일 조정','plan.test':'포지션 시험 예정일 조정',
                'practice.add':'포지션 반복 연습 기록','test.record':'현장 포지션 평가 기록',
                'quiz.assign':'학습 퀴즈 문항 배정','quiz.retry':'학습 퀴즈 재응시 · 이전 답안 보존',
                'quiz.answers':'학습 퀴즈 답안 저장','quiz.submit':'학습 퀴즈 답안 제출','quiz.grade':'제조 순서 답안 교육자 검토'}
CATEGORIES = {'technical': ['체크·저장 오류','화면·사용성','가입·로그인·권한','기타 기술 문의'],
              'content': ['내용 상충','기준 변경','설명·사진 보완','문제·채점 기준','기타 내용 문의']}



# 판본 검사 없이 최신 기록에 얹는 작업(동시에 눌러도 서로의 변경이 사라지지 않는다)
LATEST_OK = {'feedback.answer','content.log','content.reply','feedback.comment','feedback.link','content.request','content.status','content.delete','step.mark','step.close','step.reopen','feedback.send','lms.admin','step.start','step.self','step.request','step.complete','step.retry','step.memo','profile.set','config.selfEnrol'}
# v1 첫 진입의 지점(교육 과정이 있는 곳만 고를 수 있다)
BRANCHES = {'oncheon': '온천 본점', **{k: v['name'] for k, v in globals().get('_branch_courses', {}).items() if k != 'oncheon'}}

def branch_steps(branch='oncheon'):
    return globals().get('_branch_step_ids', {}).get(branch, tuple(STEPS))

def learner_branch(root, ident):
    selected = ((root.get('profiles') or {}).get(ident) or {}).get('branch')
    return selected if selected in BRANCHES else 'oncheon'

def trained_in(root, ident, learner, user_id):
    """11/26 나의 교육생(지점별): 내가 지금 체크해 둔(또는 완료한) 교육을 어느 지점 LMS 에서 했는지. 예전 기록(지점 없음)은 교육생이 고른 지점으로 본다."""
    fallback, out = learner_branch(root, ident), set()
    for x in learner['records'].values():
        where = x.get('teacherBranch') or []
        for k, w in enumerate(x.get('teacherBy') or []):
            if w == user_id: out.add((where[k] if k < len(where) else None) or fallback)
        if x.get('status') == 'done' and x.get('completedBy') == user_id: out.add(x.get('completedBranch') or fallback)
    return sorted(out)


class InquiryHTML(HTMLParser):
    """Only formatting and this author's validated education image references."""
    tags={'p','div','br','strong','b','em','i','u','ul','ol','li','blockquote'}
    def __init__(self, images):
        super().__init__(convert_charrefs=True)
        self.images=images;self.out=[];self.plain=[];self.skip=0;self.used=[]
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','iframe','object','svg','math'):
            self.skip+=1;return
        if self.skip:return
        if tag in self.tags:
            self.out.append('<'+tag+'>')
            if tag in ('br','p','div','li'):self.plain.append('\n')
        elif tag=='img':
            src=dict(attrs).get('src','')
            ident=src.removeprefix('/api/onboarding/attachments/')
            if src=='/api/onboarding/attachments/'+ident and ident in self.images:
                self.out.append('<img src="/api/onboarding/attachments/'+ident+'" alt="문의에 첨부한 사진">');self.used.append(ident)
            else:raise ValueError('문의 사진은 직접 첨부한 파일을 사용하세요.')
    def handle_endtag(self,tag):
        if tag in ('script','style','iframe','object','svg','math'):
            self.skip=max(0,self.skip-1);return
        if not self.skip and tag in self.tags and tag!='br':self.out.append('</'+tag+'>')
    def handle_data(self,data):
        if not self.skip:self.out.append(html.escape(data));self.plain.append(data)

def inquiry_rich(value, images):
    value=projects.text(value,20000)
    parser=InquiryHTML(images);parser.feed(value);parser.close()
    return ''.join(parser.out),''.join(parser.plain).strip(),parser.used


def today():
    return datetime.now(timezone(timedelta(hours=9))).date().isoformat()


def stamp():
    return datetime.now(timezone.utc).isoformat()


def day(v):
    v = projects.text(v, 10, True)
    if len(v) != 10 or date.fromisoformat(v).isoformat() != v:
        raise ValueError('유효한 날짜를 입력하세요.')
    return v


def plus(d, n):
    return (date.fromisoformat(d) + timedelta(days=n)).isoformat()


def month(d, n):
    x = date.fromisoformat(d)
    y, m = divmod(x.year * 12 + x.month - 1 + n, 12)
    return date(y, m + 1, min(x.day, calendar.monthrange(y, m + 1)[1])).isoformat()


def fit(learner):
    """Pad or trim per-check arrays when a step's check list changed length after records were saved.
    교육과정에 새로 생긴 항목은 기존 기록에 빈 기록 칸과 일정을 더한다."""
    if not learner:
        return learner
    records = learner.setdefault('records', {})
    existing_records = set(records)
    plans = learner.setdefault('planDates', {})
    join = learner.get('join') or today()
    for ident, s in STEPS.items():
        if ident not in records:
            n = len(s['checks'])
            records[ident] = dict(status='ready', self=[False]*n, teacher=[False]*n, selfAt=[None]*n, teacherAt=[None]*n, start=None,
                                  done=None, request=None, attempt=1, memo='', feedback='', history=[], lessonVersion=COURSE['version'], checkBasis=CHECK_BASIS)
            markers = [move[0] for move in _check_moves(ident) if len(move) > 3 and move[3].get('markNew')]
            if markers:
                records[ident]['kpMoves'] = markers
        if ident not in plans:
            source_plan = plans.get(s.get('planFrom'))
            plans[ident] = copy.deepcopy(source_plan) if source_plan else dict(start=plus(join, s['plan'][0]-1), end=plus(join, s['plan'][1]-1), edited=False)
    for ident, r in learner.get('records', {}).items():
        s = STEPS.get(ident)
        if not s: continue
        n = len(s['checks'])
        for move in _check_moves(ident) or [None]:
            if move and len(move) > 3 and move[0] not in (r.get('kpMoves') or []):
                # 분리 전 기록을 먼저 보관한다. 승인된 매핑의 같은 번호는 증거를 승계하고 None인 칸만 비운다.
                if len(r.get('teacher') or []) == move[1] or move[3].get('archiveAnyLength'):
                    previous = copy.deepcopy(r)
                    previous.pop('history', None)
                    previous.update(checkTexts=list(move[3]['previousChecks']), splitMigration=move[0], splitAt=stamp())
                    if move[3].get('previousTitle'):
                        previous['lessonTitle'] = move[3]['previousTitle']
                    if move[3].get('previousSources'):
                        previous['sourceSnapshot'] = copy.deepcopy(move[3]['previousSources'])
                    r['history'] = (r.get('history') or []) + [previous]
                    # 같은 업무 문항을 별도 세션으로 옮길 때만 기존 확인·완료를 1:1 승계한다.
                    # 이미 저장된 대상 세션은 덮어쓰지 않는다.
                    for target, indices in (move[3].get('transferSteps') or {}).items():
                        if target in existing_records:
                            continue
                        dest = records[target]
                        for key in ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen') + tuple(move[3].get('checkMetadata') or []):
                            if key in r and len(r[key]) == move[1]:
                                dest[key] = [copy.deepcopy(r[key][i]) for i in indices]
                        for key in ('status', 'start', 'done', 'request', 'attempt', 'lessonVersion', 'completedBy', 'completedByName', 'trainedBy', 'memo', 'feedback') + tuple(move[3].get('completionMetadata') or []):
                            if key in r:
                                dest[key] = copy.deepcopy(r[key])
                        dest.update(checkBasis=move[3]['checkBasis'], history=[copy.deepcopy(previous)], kpMoves=[move[0]])
                    for key in ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen') + tuple(move[3].get('checkMetadata') or []):
                        if key in r and (len(r[key]) == move[1] or move[3].get('archiveAnyLength')):
                            empty = False if key in ('self', 'teacher') else None
                            r[key] = [empty if i is None else r[key][i] for i in move[2]]
                    r['checkBasis'] = move[3]['checkBasis']
                    for position, (source, index) in (move[3].get('mergeChecks') or {}).items():
                        prior = records.get(source)
                        if source not in existing_records or not prior or prior.get('checkBasis') != CHECK_BASIS:
                            continue
                        for key in ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen'):
                            if key in prior and index < len(prior[key]):
                                empty = False if key in ('self', 'teacher') else None
                                r.setdefault(key, [empty] * len(move[2]))[int(position)] = copy.deepcopy(prior[key][index])
                    if r.get('status') in ('done', 'review') and not move[3].get('preserveCompletion'):
                        r.update(status='practice', done=None, request=None)
                        for key in ('completedBy', 'completedByName', 'trainedBy') + tuple(move[3].get('completionMetadata') or []):
                            r.pop(key, None)
                    if move[3].get('mergeChecks') and r.get('status') == 'ready' and any(r.get('teacher') or []):
                        r['status'] = 'practice'
                r['kpMoves'] = (r.get('kpMoves') or []) + [move[0]]
            if r.get('checkBasis') != CHECK_BASIS:
                # 체크 주체가 바뀔 때(수행 확인 → 교육 내용 → 관리자 체크) 이전 체크는 비운다. 완료된 항목은 완료로 둔다(모두 체크).
                done = r.get('status') == 'done'
                r.update(self=[False] * n, selfAt=[None] * n, selfBy=[None] * n,
                         teacher=[done] * n, teacherAt=[r.get('done') if done else None] * n, teacherBy=[None] * n, teacherName=[None] * n, checkBasis=CHECK_BASIS)
                if r.get('status') in ('review', 'practice'):
                    r['status'] = 'ready'
            if move and move[0] not in (r.get('kpMoves') or []):
                if len(r.get('teacher') or []) == move[1]:  # 변경 전 길이로 저장된 기록만 옮긴다(새 기록은 이미 새 순서)
                    for key in ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen'):
                        if key in r and len(r[key]) == move[1]:
                            empty = (r.get('status') == 'done' if key == 'teacher' else False) if key in ('self', 'teacher') else None
                            r[key] = [empty if i is None else r[key][i] for i in move[2]]
                r['kpMoves'] = (r.get('kpMoves') or []) + [move[0]]
        for key, empty in (('self', False), ('teacher', False), ('selfAt', None), ('teacherAt', None), ('selfBy', None), ('teacherBy', None), ('teacherName', None), ('teacherWhen', None)):
            if key in r and len(r[key]) != n:
                # 교육 내용이 늘어나면 빈 칸을 붙인다. 이미 완료한 교육은 완료 그대로 — 새 칸도 체크된 것으로 둔다
                fill = True if key == 'teacher' and r.get('status') == 'done' else empty
                r[key] = (list(r[key]) + [fill] * n)[:n]
    return learner


# 11/25 200명 대응: 화면용 교육 기록 캐시 {문서 번호: (변경 표시, fit 한 기록)}. 변경 표시가 같으면 다시 읽지 않는다.
# 화면(context·notices)에서 읽기만 할 때만 쓴다 — 저장(update)은 언제나 DB 에서 새로 읽어 고친다. 돌려준 기록을 고치지 않는다.
_FITTED = {}
_FITTED_LOCK = threading.Lock()


def fitted_many(db, keys):
    keys = list(dict.fromkeys(keys))
    if not keys: return {}
    stamps = projects.Rooms.stamps(db, keys)
    with _FITTED_LOCK:
        need = [k for k in keys if stamps.get(k) is None or k not in _FITTED or _FITTED[k][0] != stamps[k]]
    bodies = projects.Rooms.read_many(db, need) if need else {}
    with _FITTED_LOCK:
        for k in need:
            _FITTED[k] = (stamps.get(k), fit(bodies.get(k)))
        return {k: _FITTED[k][1] for k in keys}


def view_learner(doc, entry):
    """화면에 보내는 교육생 기록: 복사본 + 시작일, 배정된(아직 안 푼) 문제의 정답은 뺀다. 캐시된 기록을 고치지 않는다."""
    learner = copy.deepcopy(doc)
    learner.pop('requests', None)  # 같은 요청 막기 기록(서버만 쓴다)
    learner['startDate'] = entry.get('startDate', entry['join']) if entry else None
    for exam in [learner['exam'], *learner['examArchive']]:
        if exam and exam['status'] == 'assigned':
            for q in exam['questions']:
                q.pop('answer', None); q.pop('explain', None)
                if q.get('pairs'):
                    for p in q['pairs']: p.pop('right', None)
    return learner


def blank(join):
    records = {}
    plans = {}
    for ident, s in STEPS.items():
        count = len(s['checks'])
        records[ident] = dict(status='ready', self=[False]*count, teacher=[False]*count,
                              selfAt=[None]*count, teacherAt=[None]*count, start=None,
                              done=None, request=None, attempt=1, memo='', feedback='',
                              history=[], lessonVersion=COURSE['version'], checkBasis=CHECK_BASIS)
        markers = [move[0] for move in _check_moves(ident) if len(move) > 3 and move[3].get('markNew')]
        if markers:
            records[ident]['kpMoves'] = markers
        plans[ident] = dict(start=plus(join,s['plan'][0]-1), end=plus(join,s['plan'][1]-1),edited=False)
    for ident, t in TESTS.items():
        d = plus(month(join,t['month']),-t['buffer'])
        plans['test-'+ident] = dict(start=d,end=d,edited=False)
    return dict(revision=0, join=join, startDate=join, records=records, planDates=plans,
                tests={k:dict(attempts=[],planHistory=[]) for k in TESTS},
                practiceLogs=[],exam=None,examArchive=[],events=[],planHistory=[])


TARGET_MONTHS = 6
# 11/02 '나의 멘티'·'전체 멘티' 초기화: 배포 뒤 처음 한 번 모든 사람의 교육 체크·완료 기록을 비운다(교육 등록·관리자·의견·사진·입사일은 남긴다)
# (같은 날 멘토·멘티 관계와 '사원' 조건은 없앴다: 첫 화면은 부서별 구성원 표, 체크는 모든 직원)
MENTEE_RESET = 'mentee-reset-2026-11-02'
# 11/03 조직도 직책 순서(위가 먼저). 목록에 없는 직책은 그 뒤에 WORKS 순서·이름순
POSITION_ORDER = ['대표이사', '공동대표', '이사', '실장', '팀장', '부팀장', '점장', '부점장', '매니저', '사원']
CONTENT_REQUEST_TYPES = ('문구 수정', '문구 삭제', '교육 내용 추가', '사진 교체', '사진 추가', '사진 삭제', '원본 매핑 변경', '원본 문서 변경 확인', '기타')  # 11/16 사진 추가·삭제
CONTENT_REQUEST_STATUS = ('진행중', '반영됨', '반려')
# 11/06: '요청'·'처리 중'은 사실상 같은 상태 → '진행중' 하나로. 예전 기록은 읽을 때 바꿔 보여 준다(저장된 값은 그대로)
LEGACY_STATUS = {'요청': '진행중', '처리 중': '진행중', '진행 중': '진행중'}
def req_status(v): return LEGACY_STATUS.get(v, v)
# 11/06: 의견에는 상태가 없다(상태는 수정 요청 티켓에만). 알파에서 잠깐 쓰던 상태 필드(status·resolved·statusAt)는 화면에 내보내지 않는다
FEEDBACK_HIDDEN = ('status', 'resolved', 'statusAt', 'answered')
# 11/09 의견 답변 상태: 들어오면 '답변중', 관리자가 '완료'로 표시(되돌릴 수 있다). 알림은 없다(댓글만 알림)
def fb_answer(f): return '완료' if f.get('answered') else '답변중'


def source_log():
    """11/02 반영 기록(source_log.json, 저장소에 함께 커밋): 교육 내용에 반영한 업무문서(폴더·파일)와 교육 내용별 AS-IS/TO-BE. admin 화면에만."""
    p = Path(__file__).with_name('source_log.json')
    try:
        return json.loads(p.read_text(encoding='utf-8')).get('entries', [])[:50]
    except (OSError, ValueError):
        return []


def checker_ids(learner):
    """'나의 교육생' 판정: 지금 체크돼 있는 교육 내용을 체크한 사람 + 완료 처리한 사람. 체크를 풀면 빠진다(이력은 보지 않는다)."""
    out = set()
    for x in learner['records'].values():
        out.update(w for w in x.get('teacherBy') or [] if w)
        if x.get('status') == 'done' and x.get('completedBy'): out.add(x['completedBy'])
    return out


def target_date(start):
    """목표일 = 시작일(입사일)로부터 6개월 뒤. 그 달에 같은 날이 없으면 말일(8-31 → 2-28)."""
    if not start: return None
    d = date.fromisoformat(start); m = d.month - 1 + TARGET_MONTHS; y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1])).isoformat()



class Service:
    def __init__(self, store):
        self.store = store

    def root(self, db):
        root = projects.Rooms.read(db, ROOT)
        if root is None:
            return dict(format=FORMAT,revision=0,learners={},technical=[],content=[],
                        tickets=[],requests=[],audit=[],menteeReset=MENTEE_RESET)
        if root.get('format') != FORMAT:
            raise ValueError('교육 저장 영역의 기존 형식이 다릅니다. 운영자 확인이 필요합니다.')
        return root

    def identity(self, db, user):
        row = db.execute("SELECT id,name,email,role,company,status FROM access_users WHERE id=?", (user["id"],)).fetchone()
        if not row or row['status'] != 'active':
            raise PermissionError('승인된 계정으로 다시 로그인하세요.')
        return dict(row)

    def admin(self, user):
        return user['company'] == 'momos' and user['role'] == 'admin'

    def admitted(self, root, user):
        if self.admin(user): return True
        override=root.get('accessOverrides',{}).get(user['id'])
        if override is not None: return override['allowed']
        return (user['company']=='momos' or user['id'] in root['technical'] or user['id'] in root['content']
                or any(user['id'] in (x['trainer'],x['assessor']) for x in root['learners'].values()))

    def lms_admins(self, root):
        """LMS관리자 {이메일: 'admin'|'mentor'}. 기본 admin(코드 LMS_ADMIN_SEED·환경변수 LMS_ADMIN_EMAILS)은 화면에서 바꿀 수 없다."""
        seed = {e for e in LMS_ADMIN_SEED + [x.strip().lower() for x in os.environ.get('LMS_ADMIN_EMAILS', '').split(',')] if e}
        levels = {}
        for x in root.get('lmsAdmins') or []:
            email, level = (x.get('email'), x.get('level')) if isinstance(x, dict) else (x, None)
            if email and level in LMS_LEVELS: levels[str(email).lower()] = level
        levels.update({e: 'admin' for e in seed})
        return seed, levels

    def lms_level(self, root, user):
        if user.get('company') != 'momos': return None
        return self.lms_admins(root)[1].get(str(user.get('email') or '').lower())

    def lms_staff(self, root, user):
        """LMS관리자(admin): 다른 admin 을 지정·해제하고 보낸 의견을 본다(11/02: 체크·완료는 모든 직원이 한다)."""
        return self.lms_level(root, user) is not None

    def roles(self, root, user, target):
        entry = root['learners'].get(target)
        own = user['id'] == target and bool(entry)
        # 11/02: 멘토·멘티 관계 없음. 모모스 직원이면 누구나 다른 사람의 교육을 보고 체크·완료한다(본인 것은 제외).
        # 배정된 교육자·평가자도 그대로 인정. 교육 배정(config.*)은 모모스 관리자(admin)만.
        admin=self.admin(user); staff=user.get('company')=='momos'
        return dict(own=own, trainer=bool(entry and not own and (admin or staff or user['id']==entry['trainer'])),
                    assessor=bool(entry and not own and (admin or staff or user['id']==entry['assessor'])),
                    admin=admin,technical=user['id'] in root['technical'],content=user['id'] in root['content'])

    def may_view(self, root, user, target):
        p = self.roles(root,user,target)
        return target==user['id'] or p['trainer'] or p['assessor'] or p['admin']

    def reset_mentees_once(self):
        """11/02 초기화(한 번만): 모든 교육생의 체크·완료·이력을 비우고 '나의 멘티'를 비운다. 새로 만든 저장소는 처음부터 표시가 있어 건너뛴다."""
        with self.store.connect() as db:
            root = projects.Rooms.read(db, ROOT)
            if root is None: return
            if root.get('menteeReset') == MENTEE_RESET: return
            db.execute('BEGIN IMMEDIATE')
            root = self.root(db)
            if root.get('menteeReset') == MENTEE_RESET: return
            for ident, entry in root['learners'].items():
                old = projects.Rooms.read(db, entry['key']) or {}
                start = entry.get('startDate', entry['join'])
                fresh = blank(entry['join']); fresh['startDate'] = start; fresh['revision'] = int(old.get('revision') or 0) + 1
                projects.Rooms.write(db, entry['key'], fresh)
            root['menteeReset'] = MENTEE_RESET; root['revision'] += 1
            root['audit'].append(dict(at=stamp(), actor=None, action='나의 멘티·전체 멘티 초기화(교육 체크·완료 기록 삭제)', learners=len(root['learners'])))
            projects.Rooms.write(db, ROOT, root)

    def stamps_of(self, db, key):
        """11/25 변경 표시 3개: root(교육 배정·티켓·알림 등 전체 설정), learner(지금 보는 교육생 기록), all(누구든 마지막 저장)."""
        got = projects.Rooms.stamps(db, [ROOT] + ([key] if key is not None else []))
        return dict(root=got.get(ROOT), learner=got.get(key) if key is not None else None, all=projects.Rooms.change_stamp(db))

    def peek(self, user, key=None):
        """11/25 화면의 주기 확인(20초): 변경 표시만(작은 행 조회 2번). 전체 기록(get)은 표시가 바뀌었을 때만 받는다.
        key = 화면이 보고 있는 교육생 기록 번호(learnerKey). 표시는 바뀐 시각의 무작위 값일 뿐이라 내용은 드러나지 않는다."""
        with self.store.connect() as db:
            self.identity(db, user)
            return dict(stamps=self.stamps_of(db, key))

    def get(self, user, target=None):
        # 11/25 root 를 한 번만 읽는다(예전: 초기화 확인용으로 한 번 더). 초기화가 필요한 예전 저장소일 때만 초기화 뒤 다시 읽는다
        for _ in range(2):
            with self.store.connect() as db:
                root = self.root(db)
                if root.get('menteeReset') == MENTEE_RESET:
                    return self.context(db,root,self.identity(db,user),target or user['id'])
            self.reset_mentees_once()
        with self.store.connect() as db:
            return self.context(db,self.root(db),self.identity(db,user),target or user['id'])

    def context(self, db, root, user, target):
        if not self.admitted(root,user):
            raise PermissionError('현장 온보딩 접근이 허용되지 않았습니다. 관리자에게 온보딩 접근 권한을 요청하세요.')
        if not self.may_view(root,user,target):
            raise PermissionError('모모스 구성원만 다른 사람의 교육을 볼 수 있어요.')
        users = {r['id']:dict(r) for r in db.execute("SELECT id,name,company,role FROM access_users WHERE status='active'").fetchall()}
        entry = root['learners'].get(target)
        target_branch = learner_branch(root, target)
        # 11/25 200명 대응: 볼 수 있는 교육생의 기록·프로필을 한 번에 읽는다(예전: 한 명씩 3~4번 → 교육생 50명에 172번)
        visible = [i for i,x in root['learners'].items() if i in users and self.may_view(root,user,i)]
        docs = fitted_many(db, [root['learners'][i]['key'] for i in set(visible) | ({target} if entry else set())])
        import works_auth
        profiles = works_auth.read_profiles(db, visible + [user['id']])
        learner = docs[entry['key']] if entry else blank(today())
        learner = view_learner(learner, entry)
        permissions = self.roles(root,user,target)
        tickets = [copy.deepcopy(t) for t in root['tickets'] if self.ticket_visible(t,user,permissions)]
        roster = [dict(id=i,name=users[i]['name'],branch=learner_branch(root,i),join=x['join'],startDate=x.get('startDate',x['join']),trainer=users.get(x['trainer'],{}).get('name','미배정'),
                       assessor=users.get(x['assessor'],{}).get('name','미배정'))
                  for i,x in ((i,root['learners'][i]) for i in visible)]
        if not any(x['id']==user['id'] for x in roster):
            roster.insert(0,dict(id=user['id'],name=user['name'],branch=learner_branch(root,user['id']),join=None,startDate=None,trainer='미배정',assessor='미배정'))
        workspace_roles=dict(admin=self.admin(user),staff=self.lms_staff(root,user),learner=user['id'] in root['learners'],
                             trainer=any(x['trainer']==user['id'] for x in root['learners'].values()),
                             assessor=any(x['assessor']==user['id'] for x in root['learners'].values()),
                             technical=user['id'] in root['technical'],content=user['id'] in root['content'])
        review_access=any(workspace_roles[k] for k in ('admin','trainer','assessor','technical','content'))
        def dates(uid):  # 시작일 = WORKS 입사일(없으면 None → 화면에 N/A), 목표일 = 6개월 뒤
            h = (profiles.get(uid) or {}).get('hiredDate'); return dict(hiredDate=h, targetDate=target_date(h))
        summaries=[]
        # 11/02 첫 화면: 부서별 구성원 표(교육을 시작한 모든 사람, admin 포함). 부서·직책은 로그인할 때 WORKS 에서 읽어 둔 값
        for r in roster:
            item=root['learners'].get(r['id'])
            if not item: continue
            l=docs[item['key']];records=l['records']  # 읽기만(캐시된 기록 — 고치지 않는다)
            scope = branch_steps(learner_branch(root, r['id']))
            done=sum(records[i]['status']=='done' for i in scope);waiting=[i for i in scope if records[i]['status']=='review']
            started=item.get('startDate',item['join'])
            # v1 진행 현황: 시작 전이 아닌 항목의 상태만(화면이 86개 교육 기준으로 센다), 내가 체크·완료한 적이 있는지(나의 교육생)
            # 11/26 상태는 모든 지점 교육을 보낸다(화면이 보고 있는 지점 교육 기준으로 센다). branches = 교육 중인 지점
            states={i:r_['status'] for i,r_ in records.items() if i in STEPS and r_['status']!='ready'}
            prof=profiles.get(r['id']) or {}
            summaries.append(dict(**r,**dates(r['id']),org=prof.get('org'),position=prof.get('position'),trainedByMe=r['id']!=user['id'] and user['id'] in checker_ids(l),trainedIn=trained_in(root,r['id'],l,user['id']) if r['id']!=user['id'] else [],total=len(scope),done=done,waiting=waiting,states=states,canConfirm=self.roles(root,user,r['id'])['trainer'],canAssess=self.roles(root,user,r['id'])['assessor'],
                                  overdue=sum(records[i]['status']!='done' and l['planDates'][i]['end']<today() for i in scope) if started and started<=today() else 0,
                                  tests={i:dict(date=l['planDates']['test-'+i]['start'],passed=any(a['result']=='pass' for a in l['tests'][i]['attempts'])) for i in TESTS}))
        # 11/02 조직도(주소록): WORKS 부서·구성원 저장본에 LMS 교육 기록을 잇는다. 교육을 시작하지 않은 사람은 id 없음(화면에 '미접속')
        org_chart=None; org=works_auth.read_org(db)
        if org and user.get('company')=='momos':
            emails={str(r['email'] or '').lower():r['id'] for r in db.execute("SELECT id,email FROM access_users WHERE status='active' AND company='momos'").fetchall()}
            enrolled={x['id'] for x in summaries}; by_name={}
            for u in org['units']: by_name.setdefault(u['name'],u['id'])
            members,seen=[],set()
            for m in org['members']:
                lid=emails.get(m['email']); lid=lid if lid in enrolled and lid not in seen else None
                if lid: seen.add(lid)
                members.append(dict(id=lid,name=m['name'],position=m['position'],org=m['org']))
            members+=[dict(id=x['id'],name=x['name'],position=x.get('position'),org=by_name.get(x.get('org'))) for x in summaries if x['id'] not in seen]  # 주소록에 없는 LMS 계정
            mine=next((m['org'] for m in org['members'] if m['email']==str(user.get('email') or '').lower()),None) or by_name.get((profiles.get(user['id']) or {}).get('org'))
            org_chart=dict(units=org['units'],members=members,mine=mine,positions=POSITION_ORDER+[p for p in org.get('positions') or [] if p not in POSITION_ORDER])
        reviews=self.system_reviews(root) if review_access else []
        # Static teaching caveats only; processing comments, attachments and history stay restricted.
        lesson_notes=[{k:copy.deepcopy(r[k]) for k in ('id','title','category','step','relatedSteps','needed','evidence','sourceFile','sourceVersion','checkedAt') if k in r} for r in SYSTEM_REVIEWS if root.get('systemReviews',{}).get(r['id'],{}).get('status')!='applied']
        return dict(workspaceRoles=workspace_roles,educationSummary=summaries,systemReviews=reviews,reviewAccess=review_access,lessonReviewNotes=lesson_notes,
                    user=user,target=target,name=users.get(target,{}).get('name','교육생'),
                    profile=copy.deepcopy(root.get('profiles',{}).get(user['id'])), targetBranch=target_branch,
                    myDates=dates(user['id']), orgChart=org_chart, profileMissing=bool(works_auth.enabled() and not (profiles.get(user['id']) or {}).get('saved')), lmsAdmin=self.lms_staff(root,user), **(dict(ticketSeen=(root.get('ticketSeen') or {}).get(user['id']) or {}, ticketSeenSince=TICKET_SEEN_SINCE) if self.lms_staff(root,user) else {}), lmsLevel=self.lms_level(root,user), **(self.lms_admin_view(db,root) if self.lms_staff(root,user) else {}),
                    enrolled=bool(entry),scheduled=bool(learner['startDate']),today=today(),rootRevision=root['revision'],stamps=self.stamps_of(db, entry['key'] if entry else None),learnerKey=entry['key'] if entry else None,learner=learner,
                    permissions=permissions,roster=roster,tickets=tickets,
                    assets={i:copy.deepcopy(a) for i,a in root.get('assets',{}).items() if a['owner']==user['id'] or any(i in t.get('attachments',[]) or any(i in m.get('attachments',[]) for m in t['messages']) for t in tickets) or any(i in r.get('attachments',[]) for r in reviews)},
                    notifications=self.notices(db,root,user,users,docs),
                    myFeedback=self.my_feedback(root,user),
                    assignments=self.assignments(learner, bool(entry), target_branch),
                    names={t['person']:t['author'] for t in tickets},
                    configuration=dict(learners=root['learners'],technical=root['technical'],content=root['content'],
                                       accessOverrides=copy.deepcopy(root.get('accessOverrides',{})),
                                       users=[dict(u,admitted=self.admitted(root,u)) for u in users.values()]) if permissions['admin'] else None)

    def system_reviews(self,root):
        saved=root.get('systemReviews',{})
        return [dict(copy.deepcopy({k:v for k,v in r.items() if k!='image'}),**copy.deepcopy(saved.get(r['id'],dict(status='open',comment='',source='',attachments=[],history=[])))) for r in SYSTEM_REVIEWS]

    def review_system(self,db,root,user,d):
        if set(d)!={'id','status','comment','source','attachments'}: raise ValueError('수정 요청의 처리 내용을 확인하세요.')
        definition=next((r for r in SYSTEM_REVIEWS if r['id']==d['id']),None)
        if not definition: raise ValueError('수정 요청을 확인하세요.')
        if not (self.admin(user) or user['id'] in root['technical' if definition['kind']=='technical' else 'content']):
            raise PermissionError('이 종류의 수정 요청은 관리자 또는 지정된 문의 담당자가 처리합니다.')
        if d['status'] not in ('open','working','resolved','hold','applied'): raise ValueError('처리 상태를 확인하세요.')
        comment=projects.text(d['comment'],2000,True);source=projects.text(d['source'],2000)
        if d['status'] in ('resolved','applied') and not source: raise ValueError('보완 확인·반영 완료 시 자료 또는 반영 위치와 확인 판본을 기록하세요.')
        previous=root.get('systemReviews',{}).get(d['id'],dict(status='open',comment='',source='',attachments=[],history=[]))
        ids=d['attachments']
        if not isinstance(ids,list) or len(ids)>5 or len(set(ids))!=len(ids): raise ValueError('첨부는 최대 5개입니다.')
        for i in ids:
            a=root.get('assets',{}).get(i)
            if not a or (a['owner']!=user['id'] and i not in previous['attachments']): raise PermissionError('수정 요청에 연결된 첨부 또는 직접 올린 파일을 선택하세요.')
        item=dict(status=d['status'],comment=comment,source=source,attachments=ids[:],history=copy.deepcopy(previous['history']))
        item['history'].append(dict(at=stamp(),actor=user['name'],status=d['status'],comment=comment,source=source,attachments=ids[:]))
        root.setdefault('systemReviews',{})[d['id']]=item

    def ticket_visible(self,t,user,p):
        # Missing visibility means legacy private; admission is checked by callers.
        return t['person']==user['id'] or p[t['type']] or t.get('visibility')=='shared'

    def upload_asset(self,user,v):
        if not isinstance(v,dict) or set(v)!={'requestId','name','contentBase64'}:
            raise ValueError('첨부 파일 요청을 확인하세요.')
        try: ident=uuid.UUID(v['requestId']).hex
        except (ValueError,TypeError,AttributeError):raise ValueError('첨부 요청 식별자를 확인하세요.')
        name=projects.text(v['name'],200,True)
        if any(c in name for c in '/\\\x00\r\n') or any(ord(c)<32 for c in name):raise ValueError('첨부 파일명을 확인하세요.')
        encoded=v['contentBase64']
        if not isinstance(encoded,str) or len(encoded)>4*((8*1024*1024+2)//3):raise ValueError('첨부는 파일당 8MB 이하로 올려 주세요.')
        try:raw=base64.b64decode(encoded,validate=True)
        except (ValueError,binascii.Error):raise ValueError('첨부 파일을 읽을 수 없습니다.')
        if not raw or len(raw)>8*1024*1024:raise ValueError('첨부는 파일당 8MB 이하로 올려 주세요.')
        suffix=Path(name).suffix.lower();mime='application/octet-stream'
        if suffix in ('.png','.jpg','.jpeg'):
            from lms_store import image_info
            mime=image_info(raw,name)['mime']
        elif suffix=='.pdf':
            if not raw.startswith(b'%PDF-'):raise ValueError('PDF 파일 내용을 확인하세요.')
        elif suffix in ('.docx','.xlsx'):
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    names=archive.namelist()
                    if '[Content_Types].xml' not in names or not any(n.startswith('word/' if suffix=='.docx' else 'xl/') for n in names) or any('vbaproject' in n.lower() for n in names):raise ValueError()
            except (ValueError,zipfile.BadZipFile):raise ValueError('매크로 없는 Word 또는 Excel 파일을 선택하세요.')
        elif suffix in ('.txt','.csv'):
            try:raw.decode('utf-8-sig')
            except UnicodeError:raise ValueError('텍스트·CSV는 UTF-8 파일로 올려 주세요.')
        else:raise ValueError('PNG·JPEG·PDF·DOCX·XLSX·TXT·CSV 파일을 올려 주세요.')
        digest=hashlib.sha256(raw).hexdigest();created=False;path=self.store.data/'uploads'/ident
        try:
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE');user=self.identity(db,user);root=self.root(db)
                if not self.admitted(root,user):raise PermissionError('교육 참여 계정으로 로그인하세요.')
                assets=root.setdefault('assets',{})
                if ident in assets:
                    asset=assets[ident]
                    if asset['owner']!=user['id'] or asset['sha256']!=digest or asset['name']!=name:raise ValueError('첨부 요청 식별자가 중복되었습니다.')
                    return dict(asset=copy.deepcopy(asset),rootRevision=root['revision'])
                if db.execute('SELECT id FROM files WHERE id=?',(ident,)).fetchone():raise ValueError('첨부 요청 식별자가 중복되었습니다.')
                asset=dict(id=ident,name=name,size=len(raw),sha256=digest,mime=mime,owner=user['id'],createdAt=stamp())
                assets[ident]=asset;root['revision']+=1
                projects.Rooms.write(db,ROOT,root)
                db.execute('INSERT INTO files VALUES(?,?,?,?,?)',(ident,name,len(raw),digest,stamp()))
                db.execute('INSERT INTO file_access VALUES(?,?,?)',(ident,user['id'],'education:'+user['id']))
                with path.open('xb') as handle:created=True;handle.write(raw)
                if self.store.objects:self.store.objects.put('uploads',ident,raw)
                return dict(asset=copy.deepcopy(asset),rootRevision=root['revision'])
        except Exception:
            if created and path.is_file():path.unlink()
            raise

    def get_asset(self,user,ident):
        if not re.fullmatch('[a-f0-9]{32}',ident):raise FileNotFoundError()
        with self.store.connect() as db:
            user=self.identity(db,user);root=self.root(db)
            if not self.admitted(root,user):raise PermissionError('교육 참여 계정으로 로그인하세요.')
            asset=root.get('assets',{}).get(ident)
            if not asset:raise FileNotFoundError()
            attached=[t for t in root['tickets'] if ident in t.get('attachments',[]) or any(ident in m.get('attachments',[]) for m in t['messages'])]
            p=self.roles(root,user,user['id'])
            if attached:
                if not any(self.ticket_visible(t,user,p) for t in attached):raise PermissionError('이 문의의 첨부를 볼 권한이 없습니다.')
            elif any(ident in r.get('attachments',[]) for r in root.get('systemReviews',{}).values()):
                role=self.roles(root,user,user['id'])
                if not (role['admin'] or role['technical'] or role['content'] or any(user['id'] in (x['trainer'],x['assessor']) for x in root['learners'].values())): raise PermissionError('수정 요청 첨부를 볼 권한이 없습니다.')
            elif asset['owner']!=user['id']:raise PermissionError('작성 중인 첨부는 작성자만 확인할 수 있습니다.')
            binding=db.execute('SELECT task_id FROM file_access WHERE file_id=?',(ident,)).fetchone()
            if not binding or binding['task_id']!='education:'+asset['owner']:raise ValueError('첨부 연결을 확인하세요.')
        path=self.store.upload_file(ident)
        if path.stat().st_size!=asset['size'] or hashlib.sha256(path.read_bytes()).hexdigest()!=asset['sha256']:raise ValueError('첨부 파일 저장 내용을 확인하세요.')
        return path,asset['name'],asset['mime'].startswith('image/')

    def inquiry_assets(self,root,user,d):
        ids=d.get('attachments',[])
        if not isinstance(ids,list) or len(ids)>5 or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):raise ValueError('첨부는 문의·답변당 최대 5개입니다.')
        assets=root.get('assets',{})
        if any(i not in assets or assets[i]['owner']!=user['id'] for i in ids):raise PermissionError('직접 올린 첨부만 연결할 수 있습니다.')
        images={i for i in ids if assets[i]['mime'].startswith('image/')}
        return ids,images

    def assignments(self, learner, enrolled, branch='oncheon'):
        # Existing curriculum records are the assignments; a read never starts or completes practice.
        base=learner.get('startDate')
        scope = branch_steps(branch)
        available=[];waiting=[];upcoming=[];completed=[]
        for ident in scope:
            r=learner['records'][ident];p=learner['planDates'][ident]
            if r['status']=='done':completed.append(ident)
            elif r['status']=='review':waiting.append(ident)
            elif enrolled and base and (r['start'] or p['start']<=today()):available.append(ident)
            else:upcoming.append(ident)
        current=next((i for i in available if learner['records'][i]['status']=='practice'),None)
        current=current or next(iter(available),None)
        following=next(iter(sorted(upcoming,key=lambda i:(learner['planDates'][i]['start'],list(scope).index(i)))),None) if enrolled and base else None
        return dict(available=available,waiting=waiting,upcoming=upcoming,completed=completed,
                    next=current or following,nextAvailable=bool(current),
                    status='unassigned' if not enrolled else 'unscheduled' if not base else 'scheduled' if base>today() and not any(r['start'] for r in learner['records'].values()) else 'active',
                    total=len(scope))

    def update(self, user, v):
        if not isinstance(v,dict) or len(json.dumps(v).encode()) > 120000:
            raise ValueError('교육 요청 크기를 확인하세요.')
        self.reset_mentees_once()
        if set(v)-{'action','target','revision','rootRevision','requestId','data','reply'}:
            raise ValueError('허용되지 않은 교육 요청입니다.')
        action = projects.text(v.get('action'),60,True)
        target = projects.text(v.get('target'),64,True)
        rid = projects.text(v.get('requestId'),36,True)
        try: uuid.UUID(rid)
        except ValueError: raise ValueError('요청 식별자를 확인하세요.')
        data = v.get('data',{})
        if not isinstance(data,dict): raise ValueError('입력 내용을 확인하세요.')
        for field in ('step','item','test','question','ticket','learner','trainer','assessor','type','category','ref','operation','result'):
            if field in data:projects.text(data[field],200)
        digest = hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        root_action = action.startswith(('config.','ticket.','notification.','system.','profile.','lms.','feedback.','content.'))
        with self.store.connect() as db:
            # 11/25 200명 대응: 전체 설정(root)을 바꾸는 저장만 전체 잠금. 교육생 기록만 바꾸는 저장(체크 등)은 그 교육생 잠금만 잡아
            # 서로 다른 교육생의 저장이 동시에 진행된다(root 는 읽기만, 판본·요청 기록도 교육생 기록에 남긴다).
            if root_action: db.execute('BEGIN IMMEDIATE')
            user = self.identity(db,user)
            root = self.root(db)
            if not self.admitted(root,user) or not self.may_view(root,user,target):
                raise PermissionError('모모스 구성원만 다른 사람의 교육을 체크할 수 있어요.')
            entry = learner = None
            if not root_action:
                entry = root['learners'].get(target)
                if not entry: raise ValueError('관리자가 교육생·입사일·교육자를 먼저 배정해야 합니다.')
                projects.lock_learner(db, entry['key'])
                learner = fit(projects.Rooms.read(db,entry['key']))
            logs = root['requests'] if root_action else (learner.get('requests') or []) + root['requests']  # 11/24 이전 요청은 root 에 남아 있다
            old = next((r for r in logs if r['user']==user['id'] and r['id']==rid),None)
            if old and old['digest']!=digest: raise ValueError('같은 요청 식별자에 다른 내용을 저장할 수 없습니다.')
            if not old:
                if type(v.get('rootRevision' if root_action else 'revision')) is not int:
                    raise ValueError('서버 판본을 확인하세요.')
                # 같은 자리에서 교육생·관리자가 함께 쓰는 현장: 체크·요청·승인·메모·역할 선택은 '최신 기록에 내 변경만 얹는다'.
                # 저장은 한 건씩 차례로 처리되고(BEGIN IMMEDIATE / advisory lock), 상태 규칙은 education() 이 최신 기록으로 다시 확인한다.
                latest_ok = action in LATEST_OK
                if root_action and not action.startswith('notification.') and not latest_ok and v['rootRevision']!=root['revision']:
                    raise projects.Conflict('교육 배정·문의 기록이 바뀌었습니다. 새로 불러온 뒤 다시 저장하세요.')
                p = self.roles(root,user,target)
                if action == 'notification.read':
                    if set(data)!={'ids'} or not isinstance(data['ids'],list) or len(data['ids'])>200 or any(not isinstance(i,str) for i in data['ids']):
                        raise ValueError('읽을 알림 목록을 확인하세요.')
                    visible={n['id'] for n in self.notices(db,root,user)}
                    if any(i not in visible for i in data['ids']):
                        raise PermissionError('본인에게 보이는 알림만 읽음 처리할 수 있습니다.')
                    readers=root.setdefault('noticeReads',{})
                    readers[user['id']]=list(dict.fromkeys(readers.get(user['id'],[])+data['ids']))
                elif action=='notification.ticket':  # 11/16 수정 요청 티켓을 열어 봄 → 그 사람 목록에서 빨간 점을 끈다(원본 변경 티켓은 다시 바뀌면 다시 켜짐)
                    if self.lms_level(root,user)!='admin': raise PermissionError('수정 요청은 LMS관리자 admin 만 볼 수 있어요.')
                    if set(data)!={'id'} or not isinstance(data['id'],str): raise ValueError('수정 요청을 확인해 주세요.')
                    r=next((x for x in root.get('contentRequests') or [] if x.get('id')==data['id']),None)
                    if not r: raise ValueError('수정 요청을 찾지 못했어요.')
                    live={x.get('id') for x in root.get('contentRequests') or []}
                    seen={k:v for k,v in ((root.setdefault('ticketSeen',{})).get(user['id']) or {}).items() if k in live}
                    seen[r['id']]=ticket_version(r); root['ticketSeen'][user['id']]=seen
                elif action=='config.selfEnrol':
                    self.self_enrol(db,root,user,data)
                elif action=='profile.set':
                    self.set_profile(root,user,target,data)
                elif action=='lms.admin':
                    self.set_lms_admin(root,user,data)
                    if data.get('level') is None:  # 11/16 해제되면 저장된 드라이브 열쇠도 바로 지운다
                        import works_auth; works_auth.forget_refresh(db, data.get('email'))
                elif action=='feedback.send':
                    self.send_feedback(db,root,user,target,data)
                elif action=='feedback.comment':
                    self.feedback_comment(root,user,data)
                elif action=='feedback.answer':
                    self.feedback_answer(root,user,data)
                elif action=='feedback.link':
                    self.feedback_link(root,user,data)
                elif action=='content.request':
                    self.content_request(root,user,data)
                elif action=='content.status':
                    self.content_status(root,user,data)
                elif action=='content.log':
                    self.content_log(root,user,data)
                elif action=='content.reply':
                    self.content_reply(root,user,data)
                elif action=='content.delete':
                    self.content_delete(root,user,data)
                elif action.startswith('config.'):
                    if not p['admin']: raise PermissionError('교육 배정은 모모스 관리자만 변경합니다.')
                    self.configure(db,root,user,action,data)
                elif action=='system.review':
                    self.review_system(db,root,user,data)
                elif action.startswith('ticket.'):
                    self.ticket(root,user,p,action,data)
                else:  # 교육생 기록만 바꾸는 저장(위에서 그 교육생 잠금을 잡고 읽은 learner)
                    if not latest_ok and v['revision']!=learner['revision']:
                        raise projects.Conflict('다른 기기에서 교육 기록이 바뀌었습니다. 새로 불러온 뒤 다시 저장하세요.')
                    # 11/26 어느 지점 LMS 에서든 그 지점 교육을 체크할 수 있다(지점 이동·겸직). 어느 지점 교육과정에도 없는 교육(없어졌거나 합쳐진 세션)만 막는다
                    if data.get('step') and not any(data['step'] in branch_steps(b) for b in BRANCHES):
                        raise PermissionError('지금 교육과정에 없는 교육은 변경할 수 없습니다.')
                    data=dict(data);where=data.pop('branch',None)  # 11/26 체크한 화면의 지점(선택). 없으면 교육생이 고른 지점
                    self.education(db,root,user,p,learner,action,data,where if where in BRANCHES else learner_branch(root,target))
                    learner['revision']+=1
                    label=ACTION_NAMES[action]
                    if action in ('step.self','step.teacher','step.mark'):
                        label+=' · '+('체크' if data['on'] else '체크 해제')+' · '+STEPS[data['step']]['checks'][data['index']]
                    elif action=='step.retry':label+=' · '+data['reason']
                    learner['events'].append(dict(person='A',date=today(),at=stamp(),id=data.get('step',data.get('item')),
                                                 actor=user['name'],actorId=user['id'],text=label,action=action,attempt=learner['records'].get(data.get('step'),{}).get('attempt'),
                                                 detail={k:copy.deepcopy(data[k]) for k in ('step','item','index','on','date','test','question','result','reason') if k in data},
                                                 lessonVersion=COURSE['version'],sourceVersion=COURSE['sourceVersion']))
                    learner['requests']=((learner.get('requests') or [])+[dict(user=user['id'],id=rid,digest=digest)])[-200:]  # 같은 요청 두 번 저장 막기
                    projects.Rooms.write(db,entry['key'],learner)
                if root_action:
                    if not action.startswith('notification.'):root['revision']+=1
                    if action!='notification.ticket':
                        root['audit'].append(dict(at=stamp(),date=today(),actor=user['id'],name=user['name'],target=target,action=action,requestId=rid))
                    root['requests'].append(dict(user=user['id'],id=rid,digest=digest))
                    root['requests']=root['requests'][-2000:]
                    projects.Rooms.write(db,ROOT,root)
        # 11/26 가벼운 응답(reply='light', 화면의 체크 저장): 화면 전체 대신 그 교육생 기록과 변경 표시만.
        # 첫 화면 진행 현황·알림은 화면의 주기 확인·화면 이동 때 따라온다. 'all' 표시는 일부러 빼서 다음 확인 때 다시 받게 한다
        if v.get('reply') == 'light' and not root_action:
            with self.store.connect() as db:
                doc = projects.Rooms.read(db, entry['key'])
                got = projects.Rooms.stamps(db, [ROOT, entry['key']])
            return dict(light=True, target=target, learnerKey=entry['key'], rootRevision=root['revision'],
                        learner=view_learner(fit(doc), entry), stamps=dict(root=got.get(ROOT), learner=got.get(entry['key'])))
        # 11/25 응답(화면 전체)은 저장을 끝내고 잠금을 푼 뒤에 만든다(예전: 잠금을 잡은 채로 만들어 저장 하나가 1~2초씩 잠금을 붙잡았다)
        with self.store.connect() as db:
            return self.context(db,self.root(db),self.identity(db,user),target)

    def notices(self,db,root,user,users=None,docs=None):
        """Recipient-specific feed derived from saved education records; GET is read-only."""
        if users is None:
            users={r['id']:dict(r) for r in db.execute("SELECT id,name FROM access_users WHERE status='active'").fetchall()}
        items=[]
        reads=set(root.get('noticeReads',{}).get(user['id'],[]))
        def add(key,title,detail,day_value,**location):
            ident=hashlib.sha256(key.encode()).hexdigest()[:32]
            items.append(dict(id=ident,title=title,detail=detail,date=day_value,read=ident in reads,**location))
        for target,entry in root['learners'].items():
            if target not in users:continue
            own=target==user['id'];trainer=entry['trainer']==user['id'] and not own
            assessor=entry['assessor']==user['id'] and not own
            if not (own or trainer or assessor):continue
            l=docs[entry['key']] if docs is not None and entry['key'] in docs else fit(projects.Rooms.read(db,entry['key']))  # 읽기만
            name=users[target]['name']
            assigned=next((e for e in reversed(l['events']) if e.get('text')=='교육 배정·담당·입사일 확인'),None)
            if assigned:
                add('assign:'+target+':'+assigned['at'],name+' · 교육 배정',
                    '교육 시작 기준일과 담당자를 확인하세요.',assigned['date'],target=target,view='home')
            for ident,r in l['records'].items():
                if ident not in STEPS:continue  # 11/27 교육과정에서 빠진 교육의 기록은 알림에서 뺀다(기록은 그대로 둔다)
                title=STEPS[ident]['title'];attempt=str(r['attempt'])
                if trainer and r['status']=='review':
                    add('review:'+target+':'+ident+':'+attempt,name+' · '+title+' 확인 요청',
                        '항목별 실습 확인이 필요합니다.',r['request'],target=target,step=ident)
                if own and r['feedback']:
                    add('feedback:'+target+':'+ident+':'+attempt,title+' · 재실습 피드백',
                        r['feedback'],r['history'][-1].get('archived') if r['history'] else r['start'],target=target,step=ident)
                if own and r['status']=='done':
                    add('complete:'+target+':'+ident+':'+attempt,title+' · 멘토 확인 완료',
                        '확인 결과와 다음 실습을 살펴보세요.',r['done'],target=target,step=ident)
            if (own or assessor) and entry.get('startDate',entry['join']):
                for ident,t in TESTS.items():
                    attempts=l['tests'][ident]['attempts'];p=l['planDates']['test-'+ident]
                    days=(date.fromisoformat(p['start'])-date.fromisoformat(today())).days
                    if not any(a['result']=='pass' for a in attempts) and days<=7:
                        add('due:'+target+':'+ident+':'+p['start'],name+' · '+t['title']+(' 예정일 경과' if days<0 else ' 예정'),
                            '교육 담당자와 준비·응시 일정을 확인하세요.',p['start'],target=target,view='certification')
                    if own:
                        for a in attempts:
                            add('test:'+target+':'+ident+':'+str(a['attempt']),t['title']+' · 평가 결과',
                                {'pass':'통과 기록','retry':'보완·재시험','deferred':'평가 보류'}[a['result']],a['date'],target=target,view='certification')
            exam=l.get('exam')
            if trainer and exam and exam['status']=='submitted' and any(v['status']=='pending' for v in exam['results'].values()):
                add('quiz:'+target+':'+str(exam['attempt']),name+' · 서술 답안 검토 요청',
                    '제조 순서와 이유를 확인하세요.',exam['submitted'],target=target,view='trainer')
            if own and exam and exam['status']=='submitted':
                for ident,result in exam['results'].items():
                    if result.get('reviewerId'):
                        add('grade:'+target+':'+ident+':'+result['at'],'학습 퀴즈 · 멘토 검토 결과',
                            '판정과 피드백을 확인하세요.',result['date'],target=target,view='exam')
        for f in root.get('feedback') or []:
            if f.get('user') != user['id']: continue
            title=STEPS.get(f.get('step'),{}).get('title','교육 항목')
            # 11/06: 관리자의 댓글마다 알림 1건(알파에서 상태를 바꾸며 쓴 댓글도 댓글로 본다). 내용 없는 기록·자동 기록은 알림 없음
            for comment in f.get('comments') or []:
                if not comment.get('text') or comment.get('auto'): continue
                if not (comment.get('notifyAuthor') or comment.get('status')): continue  # 알림 기능 전에 단 댓글은 알림을 새로 만들지 않는다
                add('opinion-reply:'+f['id']+':'+comment['id'], '보내주신 의견에 댓글이 달렸습니다.',
                    title,comment['at'],feedback=f['id'],comment=comment['id'],kind='feedback.reply',by=comment.get('name',''),text=comment.get('text',''),step=f.get('step'))
        for t in root['tickets']:
            own=t['person']==user['id'];handler=user['id'] in root[t['type']]
            if not (own or handler):continue
            if handler and not own and t['status'] in ('received','working','review'):
                add('ticket:'+t['id'],('기술' if t['type']=='technical' else '내용')+' 문의 접수',
                    '담당 문의를 확인하세요.',t['created'],target=user['id'],view='inquiries',ticket=t['id'],kind=t['type'])
            for m in t['messages']:
                if m['actorId']!=user['id']:
                    add('reply:'+t['id']+':'+m['at'],'1:1 문의 · 새 답변',
                        '문의 상세에서 답변을 확인하세요.',m['date'],target=user['id'],view='inquiries',ticket=t['id'],kind=t['type'])
        for doc in COURSE.get('materials',[]):
            add('material:'+doc['id']+':'+doc['hash'],'교육 참고자료 반영 · '+doc['title'],
                doc['status']+' · 반영일 '+doc['reflectedAt'],doc['reflectedAt'],target=user['id'],view='materials',material=doc['id'])
        return sorted(items,key=lambda n:(n.get('date') or '',n['id']),reverse=True)[:200]

    def set_profile(self, root, user, target, d):
        """v1 첫 진입에서 고른 지점·역할을 계정에 저장한다. 다음 로그인부터는 묻지 않고, 우상단 메뉴에서 바꾼다."""
        if target != user['id']: raise PermissionError('본인의 지점·역할만 바꿀 수 있습니다.')
        if not isinstance(d,dict) or set(d)!={'branch','role'}: raise ValueError('지점과 역할을 선택해 주세요.')
        if d['branch'] not in BRANCHES: raise ValueError('교육 과정이 있는 지점을 선택해 주세요.')
        if d['role'] not in ('learner','staff'): raise ValueError('교육생 또는 관리자를 선택해 주세요.')
        if user['company']!='momos': raise PermissionError('모모스 계정만 선택할 수 있습니다.')
        if d['role']=='staff' and not self.lms_staff(root,user): raise PermissionError('관리자는 LMS관리자로 지정된 구성원만 선택할 수 있습니다.')
        root.setdefault('profiles',{})[user['id']]=dict(branch=d['branch'],role=d['role'],at=stamp())  # 누가 언제 바꿨는지는 공통 audit 에 남는다

    def mentors_of(self, db, root, target):
        """그 사람의 교육을 체크·완료한 사람(체크 해제·완료 취소 이력 포함), 처음 체크한 순. LMS관리자 의견 표의 '체크한 사람'."""
        entry = root['learners'].get(target)
        if not entry: return []
        out = {}
        def take(x):
            for who, name in zip(x.get('teacherBy') or [], x.get('teacherName') or []):
                if who: out.setdefault(who, name or '')
            if x.get('completedBy'): out.setdefault(x['completedBy'], x.get('completedByName') or '')
        for x in fit(projects.Rooms.read(db, entry['key']))['records'].values():
            take(x)
            for h in x.get('history') or []:
                if isinstance(h, dict): take(h)
        return [n for n in out.values() if n]

    def lms_admin_view(self, db, root):
        seed, levels = self.lms_admins(root)
        steps = {k: v.get('title', '') for k, v in STEPS.items()}
        mentors = {}
        def row(f):
            # 멘티 = 의견을 보낸 교육 화면의 주인(예전 의견은 보낸 사람 본인), 체크한 사람 = 그 교육을 체크·완료한 사람. 예전 '교육 과정'에서 보낸 의견은 비어 있다
            mentee = f.get('mentee', f.get('user'))
            if mentee and mentee not in mentors: mentors[mentee] = self.mentors_of(db, root, mentee)
            return dict({k: v for k, v in f.items() if k not in FEEDBACK_HIDDEN}, answer=fb_answer(f), answeredAt=(f.get('answered') or {}).get('at', ''), comments=self._comments(f), stepTitle=steps.get(f.get('step'), ''), mentee=mentee, menteeName=f.get('menteeName', f.get('name')) if mentee else '',
                        mentors=mentors.get(mentee, []) if mentee else [])
        # 11/03 admin 목록은 '이름(이메일)': 이름은 WORKS 주소록 → LMS 계정 순으로 찾는다
        import works_auth
        names = {}
        try:
            for r in db.execute('SELECT email,name FROM access_users').fetchall(): names[str(r['email'] or '').lower()] = r['name']
        except Exception:
            pass
        org = works_auth.read_org(db) or {}
        for m in org.get('members') or []:
            if m.get('email') and m.get('name'): names[str(m['email']).lower()] = m['name']
        admins = sorted((dict(email=e, name=names.get(e, ''), level=l, seed=e in seed) for e, l in levels.items()), key=lambda x: (not x['name'], x['name'], x['email']))
        return dict(lmsAdmins=admins,
                    feedback=[row(f) for f in reversed((root.get('feedback') or [])[-300:])],
                    sourceLog=source_log(),
                    contentRequests=[dict(r, status=req_status(r.get('status')), history=[dict(h, status=req_status(h.get('status'))) for h in r.get('history') or []]) for r in reversed((root.get('contentRequests') or [])[-300:])])

    def set_lms_admin(self, root, user, d):
        """admin 만 다른 admin 을 지정(level 'admin')·해제(level None)한다. 기본 admin 과 본인은 바꿀 수 없다(아무도 남지 않는 일이 없게)."""
        if self.lms_level(root, user) != 'admin': raise PermissionError('LMS관리자 권한은 admin 만 바꿀 수 있습니다.')
        if not isinstance(d, dict) or set(d) != {'email', 'level'} or d['level'] not in LMS_LEVELS + (None,): raise ValueError('이메일과 권한(admin)을 확인해 주세요.')
        email = projects.text(d['email'], 200, True).lower()
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email): raise ValueError('이메일 주소를 확인해 주세요.')
        allowed = [x.strip().lower().lstrip('@') for x in (os.environ.get('WORKS_ALLOWED_DOMAINS') or os.environ.get('WORKS_DOMAIN') or '').split(',') if x.strip()]
        if allowed and email.rsplit('@', 1)[1] not in allowed: raise ValueError(f'{", ".join(allowed)} 계정만 LMS관리자로 지정할 수 있어요.')
        seed, _ = self.lms_admins(root)
        if email in seed or email == str(user.get('email') or '').lower(): raise ValueError('기본 admin 과 본인의 권한은 바꿀 수 없어요.')
        rest = [x for x in root.get('lmsAdmins') or [] if (x.get('email') if isinstance(x, dict) else x) != email]
        root['lmsAdmins'] = rest + ([dict(email=email, level=d['level'])] if d['level'] else [])
        root['audit'].append(dict(at=stamp(), actor=user['id'], action='LMS관리자 ' + (d['level'] or '삭제'), email=email))

    # 11/03 콘텐츠 수정 요청(/v1/graph 에서 보냄): 모모스 담당자가 '지금 화면 틀 안의' 수정을 AS-IS/TO-BE 로 요청하고,
    # LMS관리자 '수정 요청' 탭에서 처리 상태를 바꾼다. 실제 반영은 저장소(v1_lessons.json)에서 하고 커밋 번호를 남긴다.
    def content_request(self, root, user, d):
        if self.lms_level(root, user) != 'admin': raise PermissionError('수정 요청은 LMS관리자 admin 만 보낼 수 있어요.')
        keys = {'target', 'type', 'field', 'asis', 'tobe', 'note', 'edit'}
        if not isinstance(d, dict) or set(d) - keys or not {'target', 'type', 'tobe'} <= set(d): raise ValueError('수정 요청 내용을 확인해 주세요.')
        t = d['target']
        if not isinstance(t, dict) or set(t) != {'kind', 'id', 'title'} or t['kind'] not in ('item', 'doc'): raise ValueError('요청 대상을 확인해 주세요.')
        if t['kind'] == 'item' and t['id'] not in STEPS: raise ValueError('요청할 교육을 확인해 주세요.')
        if d['type'] not in CONTENT_REQUEST_TYPES: raise ValueError('요청 종류를 확인해 주세요.')
        edit = self.content_edit(root, d) if 'edit' in d else None
        # 11/03 티켓 번호: REQ-1, REQ-2 … (지우지 않고 계속 올라간다). 반영 기록(source_log.json)의 tickets 와 이어진다
        seq = int(root.get('contentRequestSeq') or 0) + 1
        root['contentRequestSeq'] = seq
        item = dict(id=uuid.uuid4().hex, no=f'REQ-{seq}', at=stamp(), user=user['id'], name=user['name'], email=str(user.get('email') or ''),
                    target=dict(kind=t['kind'], id=projects.text(t['id'], 120, True), title=projects.text(t['title'], 200, True)),
                    type=d['type'], field=projects.text(d.get('field', ''), 80), asis=projects.text(d.get('asis', ''), 4000),
                    tobe=projects.text(d['tobe'], 4000, True), note=projects.text(d.get('note', ''), 2000),
                    status='진행중', history=[dict(at=stamp(), by=user['name'], status='진행중')])
        if edit: item.update(field=edit.pop('field'), edit=edit)
        items = root.setdefault('contentRequests', [])
        items.append(item)
        root['contentRequests'] = items[-2000:]

    @staticmethod
    def content_edit(root, d):
        """11/10 교육 문구 직접 수정(교육 목적·교육 내용) — '수정하기' = 반영 대기 티켓. 지금 문구와 같은지 보고, 화면과 같은 검사(수정 필요 7개)를
        서버에서 다시 한다. 하나라도 걸리면 거절. 서비스 문구는 다음 배포 때(apply_edits.py → 커밋) 바뀌고, 배포 뒤 서버가 티켓을 '반영됨'으로 닫는다."""
        e, t = d['edit'], d['target']
        if not isinstance(e, dict) or set(e) - {'part', 'index', 'kind', 'checks'} or 'part' not in e: raise ValueError('수정 내용을 확인해 주세요.')
        if d['type'] != '문구 수정' or t['kind'] != 'item': raise ValueError('교육 문구 수정은 교육의 문구 수정 요청으로만 보낼 수 있어요.')
        part, index = e['part'], e.get('index')
        if part not in ('purpose', 'kp') or (part == 'purpose' and index is not None) or (part == 'kp' and type(index) is not int): raise ValueError('고칠 곳을 확인해 주세요.')
        if 'kind' in e and e['kind'] not in content_edit.KINDS: raise ValueError('변경 종류를 확인해 주세요.')
        if not str(d.get('note') or '').strip(): raise ValueError('수정 사유를 적어 주세요.')
        busy = next((x for x in root.get('contentRequests') or [] if req_status(x.get('status')) == '진행중' and (x.get('edit') or {}).get('part') == part
                     and (x.get('edit') or {}).get('index') == index and (x.get('target') or {}).get('id') == t['id']), None)
        r = content_edit.review(Path(__file__).parent, t['id'], part, index, d.get('asis', ''), str(d['tobe']).strip(), busy and busy.get('no'))
        block = [i for i in r['items'] if i['level'] == 'block']
        if block: raise ValueError(block[0]['text'])
        # 변경 종류 = 서버 자동 추천(11/10: 화면에서 고르지 않음. BACKLOG 4번 '이미 체크한 사람에게 알리기' 때 쓴다)
        return dict(part=part, index=index, kind=r['suggest'], suggest=r['suggest'],
                    field='교육 목적' if part == 'purpose' else f'교육 내용 {index + 1}')

    def content_status(self, root, user, d):
        if self.lms_level(root, user) != 'admin': raise PermissionError('수정 요청 처리는 LMS관리자 admin 만 할 수 있어요.')
        if isinstance(d, dict) and 'status' in d: d = dict(d, status=req_status(d['status']))
        if not isinstance(d, dict) or set(d) - {'id', 'status', 'note', 'commit', 'log'} or not {'id', 'status'} <= set(d) or d['status'] not in CONTENT_REQUEST_STATUS:
            raise ValueError('처리 상태를 확인해 주세요.')
        item = next((x for x in root.get('contentRequests') or [] if x['id'] == d['id']), None)
        if not item: raise ValueError('수정 요청을 찾지 못했어요.')
        note, commit = projects.text(d.get('note', ''), 2000), projects.text(d.get('commit', ''), 40)
        if commit and not re.fullmatch(r'[0-9a-f]{7,40}', commit): raise ValueError('커밋 번호(7자리 이상)를 확인해 주세요.')
        if d['status'] == '반려' and not note: raise ValueError('반려 사유를 적어 주세요.')
        item['status'] = d['status']
        if d['status'] in ('진행중', '반영됨') and not item.get('assignee'): item['assignee'] = user['name']  # 처음 맡은 사람
        if note: item['reply'] = note
        if commit: item['commit'] = commit
        if d.get('log'): self._link_log(item, d['log'], True)
        item['history'] = (item.get('history') or []) + [dict(at=stamp(), by=user['name'], status=d['status'], **({'note': note} if note else {}), **({'commit': commit} if commit else {}))]

    # 11/03 보낸 의견: LMS관리자가 댓글을 달고, 개선 작업을 맡은 수정 요청 티켓(REQ-n)과 잇는다
    def _feedback(self, root, user, ident):
        if self.lms_level(root, user) != 'admin': raise PermissionError('보낸 의견 관리는 LMS관리자 admin 만 할 수 있어요.')
        f = next((x for x in root.get('feedback') or [] if x.get('id') == ident), None)
        if not f: raise ValueError('의견을 찾지 못했어요.')
        return f

    def my_feedback(self, root, user):
        """Authors may read their own opinions/comments, never other authors or admin-only ticket details."""
        # 11/06: 작성자에게는 의견과 댓글이 보인다. 연결한 티켓은 관리자만 본다
        fields=('id','at','user','name','step','text')
        return [dict(copy.deepcopy({k:f[k] for k in fields if k in f}), answer=fb_answer(f), comments=self._comments(f),
                     stepTitle=STEPS.get(f.get('step'),{}).get('title',''))
                for f in reversed(root.get('feedback') or []) if f.get('user')==user['id']]

    def feedback_comment(self, root, user, d):
        if not isinstance(d, dict) or set(d) != {'id', 'text'}: raise ValueError('댓글 내용을 확인해 주세요.')
        f = self._feedback(root, user, d['id'])
        f['comments'] = (f.get('comments') or []) + [dict(id=uuid.uuid4().hex, at=stamp(), user=user['id'], name=user['name'], text=projects.text(d['text'], 2000, True), notifyAuthor=True)]

    @staticmethod
    def _comments(f):
        # 댓글만(내용 있는 것). 알파에서 잠깐 쓰던 의견 상태 표시(status·auto)는 떼고 보낸다
        return [{k: v for k, v in c.items() if k not in ('status', 'auto')} for c in f.get('comments') or [] if c.get('text') and not c.get('auto')]

    def feedback_answer(self, root, user, d):
        # 11/09: 관리자가 의견을 '완료'(on) 또는 다시 '답변중'(off)으로 표시한다
        if not isinstance(d, dict) or set(d) != {'id', 'on'} or not isinstance(d['on'], bool): raise ValueError('답변 상태를 확인해 주세요.')
        f = self._feedback(root, user, d['id'])
        if d['on'] and not f.get('answered'): f['answered'] = dict(at=stamp(), user=user['id'], name=user['name'])
        elif not d['on']: f.pop('answered', None)

    def feedback_link(self, root, user, d):
        if not isinstance(d, dict) or set(d) != {'id', 'ticket', 'on'} or not isinstance(d['on'], bool): raise ValueError('연결할 티켓을 확인해 주세요.')
        f = self._feedback(root, user, d['id'])
        key = projects.text(d['ticket'], 20, True)
        if d['on'] and not any(x.get('no') == key for x in root.get('contentRequests') or []): raise ValueError(f'{key} 티켓을 찾지 못했어요.')
        rest = [k for k in f.get('tickets') or [] if k != key]
        f['tickets'] = rest + ([key] if d['on'] else [])

    # 11/04 티켓 ↔ 반영 기록: 반영 기록(source_log.json)의 tickets 와 별개로, 화면에서 티켓 쪽에 반영 기록을 골라 잇는다
    def _link_log(self, item, log_id, on):
        log_id = projects.text(log_id, 80, True)
        if on and not any(e.get('id') == log_id for e in source_log()): raise ValueError('반영 기록을 찾지 못했어요.')
        item['logs'] = [x for x in item.get('logs') or [] if x != log_id] + ([log_id] if on else [])

    def content_log(self, root, user, d):
        if self.lms_level(root, user) != 'admin': raise PermissionError('반영 기록 연결은 LMS관리자 admin 만 할 수 있어요.')
        if not isinstance(d, dict) or set(d) != {'id', 'log', 'on'} or not isinstance(d['on'], bool): raise ValueError('연결할 반영 기록을 확인해 주세요.')
        item = next((x for x in root.get('contentRequests') or [] if x['id'] == d['id']), None)
        if not item: raise ValueError('수정 요청을 찾지 못했어요.')
        self._link_log(item, d['log'], d['on'])

    def content_reply(self, root, user, d):
        """11/04 처리 메모 고치기(text) · 지우기(빈 text). 이력에 남은 같은 메모도 정리하고 '처리 메모 수정/삭제'만 남긴다."""
        if self.lms_level(root, user) != 'admin': raise PermissionError('처리 메모는 LMS관리자 admin 만 고칠 수 있어요.')
        if not isinstance(d, dict) or set(d) != {'id', 'text'} or not isinstance(d['text'], str): raise ValueError('처리 메모를 확인해 주세요.')
        item = next((x for x in root.get('contentRequests') or [] if x['id'] == d['id']), None)
        if not item: raise ValueError('수정 요청을 찾지 못했어요.')
        text = projects.text(d['text'], 2000) if d['text'].strip() else ''
        old = item.get('reply') or ''
        if not old and not text: raise ValueError('지울 처리 메모가 없어요.')
        for h in item.get('history') or []:
            if old and h.get('note') == old: h.pop('note', None)
        if text: item['reply'] = text
        else: item.pop('reply', None)
        item['history'] = (item.get('history') or []) + [dict(at=stamp(), by=user['name'], status=item['status'], edit='처리 메모 ' + ('수정' if text else '삭제'))]
        root['audit'].append(dict(at=stamp(), actor=user['id'], action='처리 메모 ' + ('수정' if text else '삭제'), ticket=item.get('no') or item['id']))

    def content_delete(self, root, user, d):
        """11/03 반려한 요청만 목록에서 지운다(번호는 다시 쓰지 않는다). 지운 기록은 audit 에 남긴다."""
        if self.lms_level(root, user) != 'admin': raise PermissionError('수정 요청 삭제는 LMS관리자 admin 만 할 수 있어요.')
        if not isinstance(d, dict) or set(d) != {'id'}: raise ValueError('지울 수정 요청을 확인해 주세요.')
        item = next((x for x in root.get('contentRequests') or [] if x['id'] == d['id']), None)
        if not item: raise ValueError('수정 요청을 찾지 못했어요.')
        if item.get('status') != '반려': raise ValueError('반려한 요청만 지울 수 있어요.')
        root['contentRequests'] = [x for x in root['contentRequests'] if x['id'] != d['id']]
        root['audit'].append(dict(at=stamp(), actor=user['id'], action='수정 요청 삭제', ticket=item.get('no') or item['id'], title=item['target']['title']))

    def name_of(self, db, ident):
        row = db.execute('SELECT name FROM access_users WHERE id=?', (ident,)).fetchone()
        return row['name'] if row else ''

    def send_feedback(self, db, root, user, target, d):
        """교육 화면의 '의견 보내기'. 본인 교육 화면이나, 볼 수 있는 다른 사람의 교육 화면에서 보낸다.
        LMS관리자(admin) 화면의 표(멘티·체크한 사람·보낸사람·시간·교육 과정·의견)로 모인다."""
        if target != user['id'] and not self.roles(root, user, target)['trainer']:
            raise PermissionError('본인 교육 화면이나 구성원의 교육 화면에서만 의견을 보낼 수 있어요.')
        if not isinstance(d, dict) or set(d) != {'step', 'text'} or d['step'] not in STEPS: raise ValueError('의견을 보낼 교육을 확인해 주세요.')
        text = projects.text(d['text'], 2000, True)
        items = root.setdefault('feedback', [])
        mentee = target
        items.append(dict(id=uuid.uuid4().hex, at=stamp(), user=user['id'], name=user['name'], email=str(user.get('email') or ''), step=d['step'], text=text,
                          mentee=mentee, menteeName=(user['name'] if mentee == user['id'] else self.name_of(db, mentee)) if mentee else ''))
        root['feedback'] = items[-2000:]

    def self_enrol(self, db, root, user, d):
        """처음 들어온 교육생을 바로 등록한다: 입사일·교육 시작일 = 오늘, 담당자 미배정(관리자 누구나 확인)."""
        if d not in ({}, None): raise ValueError('자동 등록에는 입력 항목이 없습니다.')
        if user['company']!='momos': raise PermissionError('모모스 계정만 교육을 시작할 수 있습니다.')
        if user['id'] in root['learners']: return
        key=-int(uuid.uuid4().hex[:7],16)-10000
        while db.execute('SELECT 1 FROM metadata WHERE id=?',(key,)).fetchone():key-=1
        start=today()
        root['learners'][user['id']]=dict(key=key,join=start,startDate=start,trainer=None,assessor=None)
        learner=blank(start); learner['startDate']=start
        learner['events'].append(dict(person='A',date=start,at=stamp(),actor=user['name'],actorId=user['id'],id=None,
                                     text='교육 시작 (처음 접속한 날)',attempt=None,lessonVersion=COURSE['version'],sourceVersion=COURSE['sourceVersion']))
        projects.Rooms.write(db,key,learner)
        root['audit'].append(dict(at=stamp(),actor=user['id'],action='교육 자동 등록',learner=user['id'],previous=None,next=copy.deepcopy(root['learners'][user['id']])))

    def configure(self, db, root, user, action, d):
        active = {r['id']:dict(r) for r in db.execute("SELECT id,name,company FROM access_users WHERE status='active'").fetchall()}
        if action=='config.access':
            if set(d)!={'user','allowed','reason'} or d.get('user') not in active or type(d.get('allowed')) is not bool:
                raise ValueError('승인된 계정과 접근 여부를 확인하세요.')
            account=self.identity(db,{'id':d['user']})
            if self.admin(account): raise ValueError('온보딩 관리자의 접근은 차단할 수 없습니다.')
            reason=projects.text(d['reason'],1000,True)
            previous=copy.deepcopy(root.get('accessOverrides',{}).get(d['user']))
            root.setdefault('accessOverrides',{})[d['user']]=dict(allowed=d['allowed'],reason=reason,actor=user['id'],name=user['name'],at=stamp())
            root['audit'].append(dict(at=stamp(),actor=user['id'],action='온보딩 접근 권한',user=d['user'],previous=previous,next=copy.deepcopy(root['accessOverrides'][d['user']])))
            return
        if action=='config.support':
            if set(d)!={'technical','content'}: raise ValueError('문의 담당을 확인하세요.')
            previous={kind:root[kind][:] for kind in ('technical','content')}
            for kind in ('technical','content'):
                ids=d[kind]
                if not isinstance(ids,list) or len(ids)>30 or any(not isinstance(i,str) or i not in active for i in ids):
                    raise ValueError('승인된 문의 담당 계정을 선택하세요.')
                if kind=='content' and any(active[i]['company']!='momos' for i in ids):
                    raise ValueError('내용 검토 담당은 모모스 계정으로 지정하세요.')
                root[kind]=list(dict.fromkeys(ids))
            root['audit'].append(dict(at=stamp(),actor=user['id'],action='문의 담당 배정',previous=previous,next=copy.deepcopy(d)))
            return
        if action!='config.enrol' or set(d) not in ({'learner','trainer','assessor','join'}, {'learner','trainer','assessor','join','startDate'}):
            raise ValueError('교육 배정 항목을 확인하세요.')
        ident=d['learner']; join=day(d['join'])
        if ident not in active or active[ident]['company']!='momos' or join>today():
            raise ValueError('승인된 모모스 교육생과 실제 입사일을 선택하세요.')
        start_date=(day(d['startDate']) if d['startDate'] not in ('',None) else None) if 'startDate' in d else join
        if start_date and start_date<join:
            raise ValueError('교육 시작일은 입사일 이후로 지정하세요.')
        for k in ('trainer','assessor'):
            if d[k] not in active or d[k]==ident:
                raise ValueError('교육생과 다른 승인된 교육자·평가자를 지정하세요.')
        entry=root['learners'].get(ident)
        previous=copy.deepcopy(entry)
        if not entry:
            key=-int(uuid.uuid4().hex[:7],16)-10000
            while db.execute('SELECT 1 FROM metadata WHERE id=?',(key,)).fetchone():key-=1
            entry=root['learners'][ident]=dict(key=key,join=join,startDate=start_date,trainer=d['trainer'],assessor=d['assessor'])
            learner=blank(join)
            learner['startDate']=start_date
            if start_date:learner['planDates']=blank(start_date)['planDates']
        else:
            learner=fit(projects.Rooms.read(db,entry['key']))
            learner.setdefault('startDate',entry.get('startDate',learner['join']))
            if join!=learner['join']:
                self.join_change(learner,join,user,rebase=learner['startDate'] is None and start_date is None)
            if start_date!=learner['startDate']:
                self.start_change(learner,start_date,user)
            entry.update(join=join,startDate=start_date,trainer=d['trainer'],assessor=d['assessor'])
            learner['revision']+=1
        learner['events'].append(dict(person='A',date=today(),at=stamp(),actor=user['name'],actorId=user['id'],id=None,
                                     text='교육 배정·담당·입사일 확인',attempt=None,lessonVersion=COURSE['version'],sourceVersion=COURSE['sourceVersion']))
        projects.Rooms.write(db,entry['key'],learner)
        root['audit'].append(dict(at=stamp(),actor=user['id'],action='교육 배정',learner=ident,previous=previous,next=copy.deepcopy(entry)))

    def join_change(self,l,join,user,rebase=True):
        dates=self.actual_dates(l)
        if join>today() or dates and join>min(dates):
            raise ValueError('입사일은 실제 기록일 이후로 변경할 수 없습니다.')
        delta=(date.fromisoformat(join)-date.fromisoformat(l['join'])).days
        previous=copy.deepcopy(l['planDates'])
        for k,p in l['planDates'].items() if rebase else []:
            t=TESTS.get(k.removeprefix('test-')) if k.startswith('test-') else None
            if t and not p['edited']:p['start']=p['end']=plus(month(join,t['month']),-t['buffer'])
            else:p['start']=plus(p['start'],delta);p['end']=plus(p['end'],delta)
        l['planHistory'].append(dict(at=stamp(),actor=user['name'],oldJoin=l['join'],join=join,previous=previous,next=copy.deepcopy(l['planDates'])))
        l['join']=join

    def actual_dates(self,l):
        dates=[]
        for r in l['records'].values():
            for current in [r,*r.get('history',[])]:
                dates.extend(x for x in [current.get('start'),current.get('request'),current.get('done'),*current.get('selfAt',[]),*current.get('teacherAt',[])] if x)
        dates.extend(x['date'] for x in l['practiceLogs'])
        dates.extend(a['date'] for t in l['tests'].values() for a in t['attempts'])
        dates.extend(e['date'] for e in l['events'] if e.get('id'))
        for exam in [l['exam'],*l['examArchive']]:
            if exam and exam.get('submitted'):dates.append(exam['submitted'])
        return dates

    def start_change(self,l,start,user):
        dates=self.actual_dates(l)
        if dates and (not start or start>min(dates)):
            raise ValueError('교육 시작일은 실제 수행 이력보다 뒤로 옮기거나 지울 수 없습니다.')
        previous=copy.deepcopy(l['planDates'])
        before=l.get('startDate',l['join'])
        if start or before:
            base=before or l['join']
            anchor=start or l['join']
            delta=(date.fromisoformat(anchor)-date.fromisoformat(base)).days
            for k,p in l['planDates'].items():
                t=TESTS.get(k.removeprefix('test-')) if k.startswith('test-') else None
                if t and not p['edited']:p['start']=p['end']=plus(month(anchor,t['month']),-t['buffer'])
                else:p['start']=plus(p['start'],delta);p['end']=plus(p['end'],delta)
        l['planHistory'].append(dict(at=stamp(),actor=user['name'],oldStart=before,startDate=start,
                                    previous=previous,next=copy.deepcopy(l['planDates'])))
        l['startDate']=start

    def education(self,db,root,user,p,l,action,d,branch='oncheon'):
        fields={'step.mark':{'step','index','on'},'step.close':{'step'},'step.reopen':{'step'},'step.start':{'step'},'step.self':{'step','index','on'},'step.request':{'step'},
                'step.teacher':{'step','index','on'},'step.complete':{'step'},'step.retry':{'step','reason'},
                'step.memo':{'step','memo'},'schedule.reason':{'item','reason'},'plan.save':{'plans'},'plan.test':{'test','date'},
                'practice.add':{'step','date','condition','observation'},
                'test.record':{'test','date','result','criteria','feedback','confirmed'},
                'quiz.assign':set(),'quiz.retry':set(),'quiz.answers':{'answers'},'quiz.submit':{'answers'},
                'quiz.grade':{'question','result','feedback'}}
        if action not in fields or set(d)!=fields[action]:raise ValueError('교육 작업과 입력 항목을 확인하세요.')
        teacher=action in ('step.teacher','step.complete','step.mark','step.close','step.reopen','plan.save','plan.test','quiz.grade')
        if action=='schedule.reason':
            permitted=p['own'] or (p['assessor'] if d['item'].startswith('test-') else p['trainer'])
            if not permitted:raise PermissionError('본인 또는 배정된 해당 교육 담당자만 지연 사유를 기록합니다.')
        if teacher and not p['trainer'] or action=='test.record' and not p['assessor']:
            raise PermissionError('배정된 교육자·평가자만 확인합니다. 자기 승인은 허용하지 않습니다.')
        if not teacher and action not in ('test.record','schedule.reason') and not (p['own'] or action=='step.retry' and p['trainer']):
            raise PermissionError('직원 실습·답안은 해당 직원만 기록합니다.')
        baseline=l.get('startDate',l['join'])
        if not baseline:
            raise ValueError('교육 시작일을 먼저 지정하세요. 과정은 미리 볼 수 있습니다.')
        ident=d.get('step');s=STEPS.get(ident);r=l['records'].get(ident)
        if action.startswith('step.') or action=='practice.add':
            if not s:raise ValueError('배정된 교육 단계를 선택하세요.')
        if action=='step.start':
            if r['status'] not in ('ready','practice'):raise ValueError('확인 요청·완료 단계는 재실습으로 시작하세요.')
            r['status']='practice';r['start']=r['start'] or today()
        elif action in ('step.self','step.teacher'):
            k='teacher' if action=='step.teacher' else 'self'
            if (k=='teacher' and r['status']!='review') or (k=='self' and r['status'] not in ('ready','practice')):
                raise ValueError('현재 단계 상태에서 이 체크를 변경할 수 없습니다.')
            i=d['index']
            if type(i) is not int or not 0<=i<len(s['checks']) or type(d['on']) is not bool:raise ValueError('체크 항목을 확인하세요.')
            r[k][i]=d['on'];r[k+'At'][i]=today() if d['on'] else None
            r.setdefault(k+'By',[None]*len(s['checks']))[i]=user['id'] if d['on'] else None
            if k=='self':r['status']='practice';r['start']=r['start'] or today()
        elif action=='step.mark':
            # v1(10/30): 관리자가 교육생 기록에 들어가 교육 내용을 하나씩 체크한다. 누가·언제 체크했는지 남고, 다른 관리자가 이어서 체크할 수 있다
            if r['status'] not in ('ready','practice'):raise ValueError('완료한 교육은 체크를 바꿀 수 없어요. 완료를 취소한 뒤 바꿔 주세요.')
            i=d['index']
            if type(i) is not int or not 0<=i<len(s['checks']) or type(d['on']) is not bool:raise ValueError('체크 항목을 확인하세요.')
            n=len(s['checks'])
            for k in ('teacherBy','teacherName','teacherWhen'):r.setdefault(k,[None]*n)
            r['teacher'][i]=d['on'];r['teacherAt'][i]=today() if d['on'] else None;r['teacherWhen'][i]=stamp() if d['on'] else None  # 화면에는 체크한 관리자와 일시
            r['teacherBy'][i]=user['id'] if d['on'] else None;r['teacherName'][i]=user['name'] if d['on'] else None
            r.setdefault('teacherBranch',[None]*n)[i]=branch if d['on'] else None  # 11/26 어느 지점 LMS 에서 체크했는지(나의 교육생)
            r['status']='practice' if any(r['teacher']) else 'ready';r['start']=r['start'] or today()
        elif action=='step.close':
            if r['status'] not in ('ready','practice') or not all(r['teacher']):raise ValueError('교육 내용을 모두 체크한 뒤 완료할 수 있어요.')
            r['status']='done';r['done']=today();r['completedBy']=user['id'];r['completedByName']=user['name'];r['completedBranch']=branch
        elif action=='step.reopen':
            if r['status']!='done':raise ValueError('완료한 항목만 완료를 취소할 수 있어요.')
            history=copy.deepcopy(r['history']);old=copy.deepcopy(r);old.pop('history');old['reopened']=today();old['reopenedBy']=user['id'];history.append(old)
            r['history']=history;r['status']='practice';r['done']=None
            for k in ('trainedBy','completedBy','completedByName','completedBranch'):r.pop(k,None)
        elif action=='step.request':
            if r['status']!='practice' or not all(r['self']):raise ValueError('직원 실습 체크를 모두 완료하세요.')
            r['status']='review';r['request']=today()
        elif action=='step.complete':
            # v1: 관리자는 항목별로 체크하지 않고, 교육생이 확인 요청한 항목을 보고 한 번에 확인 완료한다
            if r['status']!='review':raise ValueError('교육생이 확인 요청한 항목만 확인 완료할 수 있습니다.')
            n=len(s['checks']);by=r.setdefault('teacherBy',[None]*n)
            for i in range(n):
                if not r['teacher'][i]:r['teacher'][i]=True;r['teacherAt'][i]=today();by[i]=user['id']
            r['status']='done';r['done']=today();r['completedBy']=user['id']
        elif action=='step.memo':
            if r['status'] not in ('ready','practice'):raise ValueError('확인 요청·완료 후 메모는 보존합니다.')
            r['memo']=projects.text(d['memo'],4000)
        elif action=='step.retry':
            if r['status'] not in ('review','done'):raise ValueError('확인 요청 또는 완료된 항목만 재교육으로 돌릴 수 있습니다.')
            reason=projects.text(d['reason'],2000,True)
            history=copy.deepcopy(r['history']);old=copy.deepcopy(r);old.pop('history');old['archived']=today();old['archivedBy']=user['id'];history.append(old)
            new=blank(l['join'])['records'][ident];new.update(history=history,attempt=r['attempt']+1,feedback=reason)
            l['records'][ident]=new
        elif action=='schedule.reason':
            item=d['item']
            if item not in STEPS and item not in {'test-'+k for k in TESTS}:
                raise ValueError('교육 실습 또는 포지션 시험을 선택하세요.')
            plan=l['planDates'][item]
            if item in STEPS:
                current=l['records'][item]
                started,finished,attempt=current['start'],current['done'],current['attempt']
            else:
                attempts=l['tests'][item[5:]]['attempts']
                passed=sorted((a for a in attempts if a['result']=='pass'),key=lambda a:a['date'])
                last=passed[0] if passed else attempts[-1] if attempts else None
                started=finished=last['date'] if last else None
                attempt=last['attempt'] if last else None
            start_days=max(0,(date.fromisoformat(started)-date.fromisoformat(plan['start'])).days) if started else 0
            end_days=max(0,(date.fromisoformat(finished or today())-date.fromisoformat(plan['end'])).days)
            if not start_days and not end_days:raise ValueError('현재 계획보다 지연된 항목에 사유를 기록하세요.')
            reason=projects.text(d['reason'],2000,True)
            l.setdefault('delayNotes',[]).append(dict(item=item,reason=reason,at=stamp(),date=today(),
                actor=user['name'],actorId=user['id'],plan=copy.deepcopy(plan),start=started,end=finished,
                startDays=start_days,endDays=end_days,attempt=attempt))
        elif action=='plan.save':
            scope = set(branch_steps(branch))
            if not isinstance(d['plans'],dict) or set(d['plans']) != scope:raise ValueError('해당 지점의 전체 실습 계획을 확인하세요.')
            previous=copy.deepcopy(l['planDates'])
            for k,v in d['plans'].items():
                if not isinstance(v,dict) or set(v)!={'start','end'}:raise ValueError('예정일 항목을 확인하세요.')
                a,b=day(v['start']),day(v['end'])
                if a<baseline or a>b:raise ValueError('예정 시작·끝일은 교육 시작일 이후 순서대로 입력하세요.')
                l['planDates'][k]=dict(start=a,end=b,edited=True)
            l['planHistory'].append(dict(at=stamp(),actor=user['name'],previous=previous,next=copy.deepcopy(l['planDates'])))
        elif action=='plan.test':
            k=d['test'];a=day(d['date'])
            if k not in TESTS or a<baseline:raise ValueError('시험 종류·예정일을 확인하세요.')
            prev=l['planDates']['test-'+k]['start']
            l['tests'][k]['planHistory'].append(dict(previous=prev,next=a,changed=today(),actor=user['name'],at=stamp()))
            l['planDates']['test-'+k]=dict(start=a,end=a,edited=True)
        elif action=='practice.add':
            a=day(d['date'])
            if s['unit'] not in TESTS or not l['join']<=a<=today():raise ValueError('포지션 연습일은 입사일 이후 오늘까지 입력하세요.')
            l['practiceLogs'].append(dict(id=uuid.uuid4().hex,step=ident,date=a,condition=projects.text(d['condition'],1000,True),
                                         observation=projects.text(d['observation'],4000,True),attempt=r['attempt'],educationVersion=COURSE['version'],actor=user['name'],at=stamp()))
        elif action=='test.record':
            k=d['test'];a=day(d['date']);result=d['result']
            if k not in TESTS or not l['join']<=a<=today() or result not in ('pass','retry','deferred') or type(d['confirmed']) is not bool:
                raise ValueError('시험 종류·실제 평가일·판정을 확인하세요.')
            attempts=l['tests'][k]['attempts']
            if attempts and a<attempts[-1]['date']:raise ValueError('이전 시험 이후의 실제 시험일을 입력하세요.')
            if result=='pass' and not d['confirmed']:raise ValueError('현장 평가 기준을 확인한 통과 결과만 기록하세요.')
            attempts.append(dict(attempt=len(attempts)+1,date=a,result=result,criteria=projects.text(d['criteria'],2000,True),
                                 feedback=projects.text(d['feedback'],4000,True),confirmed=d['confirmed'],assessor=user['name'],assessorId=user['id'],
                                 educationVersion=COURSE['version'],sourceVersion=COURSE['sourceVersion'],at=stamp()))
        elif action in ('quiz.assign','quiz.retry'):
            if action=='quiz.retry':
                if not l['exam'] or l['exam']['status']!='submitted':raise ValueError('제출된 이전 답안을 보존한 뒤 재응시하세요.')
                l['examArchive'].append(copy.deepcopy(l['exam']));l['exam']=None
            if l['exam']:raise ValueError('이미 배정된 문제가 있습니다.')
            qs=[];previous=l['examArchive'][-1]['questions'] if l['examArchive'] else []
            # Distinct current variants where possible; random choices never change after assignment.
            others=[]
            for entry in root['learners'].values():
                if len(others)>200:break
                other=fit(projects.Rooms.read(db,entry['key']))
                if other and other['exam']:others.extend(other['exam']['questions'])
            for kind in ('choice','photo','match','order'):
                pool=[q for q in QUESTIONS.values() if q['type']==kind]
                avoid={q['id'] for q in previous+others}
                q=copy.deepcopy(secrets.choice([x for x in pool if x['id'] not in avoid] or pool))
                for field in ('options','items'):
                    if field in q:
                        a=q[field][:];secrets.SystemRandom().shuffle(a)
                        q['display' if field=='items' else field]=a
                if 'pairs' in q:
                    q['choices']=[p['right'] for p in q['pairs']];secrets.SystemRandom().shuffle(q['choices'])
                qs.append(q)
            l['exam']=dict(attempt=len(l['examArchive'])+1,date=today(),status='assigned',questions=qs,
                           answers={q['id']:dict(order=q['display'][:],reason='') if q['type']=='order' else ['']*len(q['pairs']) if q['type']=='match' else '' for q in qs},
                           results={},submitted=None)
        elif action in ('quiz.answers','quiz.submit'):
            t=l['exam']
            if not t or t['status']!='assigned':raise ValueError('답안 작성 중인 시험만 저장·제출합니다.')
            answers=d['answers']
            if not isinstance(answers,dict) or set(answers)!=set(t['answers']):raise ValueError('배정된 문제의 답안을 확인하세요.')
            for q in t['questions']:
                a=answers[q['id']]
                if q['type']=='order':
                    if not isinstance(a,dict) or set(a)!={'order','reason'} or not isinstance(a['order'],list) or not all(isinstance(x,str) for x in a['order']) or sorted(a['order'])!=sorted(q['items']):raise ValueError('음료 순서를 확인하세요.')
                    a['reason']=projects.text(a['reason'],4000,action=='quiz.submit')
                elif q['type']=='match':
                    if not isinstance(a,list) or len(a)!=len(q['pairs']) or any(x not in q['choices']+[''] for x in a):raise ValueError('연결 답안을 확인하세요.')
                    if action=='quiz.submit' and not all(a):raise ValueError('모든 연결 답안을 입력하세요.')
                elif not isinstance(a,str) or a not in q['options']+[''] or action=='quiz.submit' and not a:
                    raise ValueError('모든 선택 답안을 입력하세요.')
            t['answers']=copy.deepcopy(answers)
            if action=='quiz.submit':
                for q in t['questions']:
                    a=answers[q['id']]
                    correct=all(x['right']==a[i] for i,x in enumerate(q['pairs'])) if q['type']=='match' else a==q.get('answer')
                    t['results'][q['id']]=dict(status='pending' if q['type']=='order' else 'correct' if correct else 'incorrect',
                                              feedback=q.get('explain','교육자가 순서와 이유를 검토합니다. 미확정 제조 순서를 자동 채점하지 않습니다.'))
                t.update(status='submitted',submitted=today(),submittedAt=stamp())
        elif action=='quiz.grade':
            t=l['exam'];ident=d['question']
            if not t or t['status']!='submitted' or not any(q['id']==ident and q['type']=='order' for q in t['questions']) or d['result'] not in ('adequate','repractice'):
                raise ValueError('제출된 제조 순서 답안과 판단을 확인하세요.')
            t.setdefault('gradeHistory',[]).append(copy.deepcopy(t['results'][ident]))
            t['results'][ident]=dict(status=d['result'],feedback=projects.text(d['feedback'],4000,True),date=today(),at=stamp(),reviewer=user['name'],reviewerId=user['id'])

    def ticket(self,root,user,p,action,d):
        if action=='ticket.create':
            fields={'type','category','title','body','expected','proposal','step','ref'}
            if not fields.issubset(d) or set(d)-fields-{'visibility','bodyHtml','expectedHtml','attachments'} or d['type'] not in CATEGORIES or d['category'] not in CATEGORIES[d['type']]:raise ValueError('문의 종류·분류를 확인하세요.')
            s=STEPS.get(d['step']) if d['step'] else None
            if d['step'] and not s:raise ValueError('관련 교육 단계를 확인하세요.')
            ref=d['ref'] or (s['ref'] if s else '')
            if ref and ref not in COURSE['refs']:raise ValueError('관련 기준을 확인하세요.')
            visibility=d.get('visibility','private')
            if visibility not in ('private','shared'):raise ValueError('문의 공유 범위를 선택하세요.')
            ids,images=self.inquiry_assets(root,user,d)
            body_html,body_text,body_images=inquiry_rich(d.get('bodyHtml',''),images)
            expected_html,expected_text,_=inquiry_rich(d.get('expectedHtml',''),images)
            body=projects.text(body_text if d.get('bodyHtml') else d['body'],4000)
            if not body and not body_images:raise ValueError('상황 설명이나 사진을 넣어 주세요.')
            root['tickets'].append(dict(id=uuid.uuid4().hex,person=user['id'],author=user['name'],store='온천본점',
                type=d['type'],category=d['category'],title=projects.text(d['title'],120,True),body=body,bodyHtml=body_html,expectedHtml=expected_html,visibility=visibility,attachments=ids,
                expected=projects.text(expected_text if d.get('expectedHtml') else d['expected'],2000),proposal=projects.text(d['proposal'],2000),step=d['step'],ref=ref,
                sourceVersion=COURSE['sourceVersion'],sourceFile=COURSE['refs'].get(ref,{}).get('file',''),wikiHash=COURSE['wikiHash'],lessonVersion=COURSE['version'],
                created=today(),createdAt=stamp(),status='received',messages=[],decision=None,
                history=[dict(date=today(),at=stamp(),actor=user['name'],action='문의 접수')]))
            return
        t=next((x for x in root['tickets'] if x['id']==d.get('ticket')),None)
        if not t or not (t['person']==user['id'] or p[t['type']]):raise PermissionError('본인 문의 또는 배정된 종류의 문의만 열 수 있습니다.')
        if action=='ticket.reply' and {'ticket','text'}.issubset(d) and not set(d)-{'ticket','text','html','attachments'}:
            if t['status']=='closed':raise ValueError('종료된 문의에는 새 문의로 접수하세요.')
            ids,images=self.inquiry_assets(root,user,d)
            rich,text,image_ids=inquiry_rich(d.get('html',''),images)
            text=projects.text(text if d.get('html') else d['text'],4000)
            if not text and not image_ids and not ids:raise ValueError('답변 내용을 입력하세요.')
            t['messages'].append(dict(actor=user['name'],actorId=user['id'],date=today(),at=stamp(),text=text,html=rich,attachments=ids))
        elif action=='ticket.status' and set(d)=={'ticket','operation','reason'}:
            if not p[t['type']]:raise PermissionError('문의 종류별 담당만 처리 상태를 변경합니다.')
            op=d['operation'];reason=projects.text(d['reason'],2000,True)
            if op=='work' and t['status']=='received':t['status']='working' if t['type']=='technical' else 'review'
            elif op=='answer' and t['status'] in ('received','working','review') and any(m['actorId']!=t['person'] for m in t['messages']):t['status']='answered'
            elif op=='approve' and t['type']=='content' and t['status'] in ('review','answered') and t['proposal'] and p['content']:
                t['status']='approved';t['decision']=dict(actor=user['name'],date=today(),at=stamp(),reason=reason,status='정본 반영 미실행')
            elif op=='close' and t['status']=='answered':t['status']='closed'
            else:raise ValueError('현재 문의 상태에서 가능한 처리를 확인하세요.')
            t['history'].append(dict(actor=user['name'],actorId=user['id'],date=today(),at=stamp(),action=op,reason=reason))
        else:raise ValueError('문의 작업과 입력 항목을 확인하세요.')
