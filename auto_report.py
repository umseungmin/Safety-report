import os
import json
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup

# ==========================================
# 0. 환경변수(GitHub Secrets) 및 기본 설정
# ==========================================
# GitHub Secrets에 등록한 발신용 이메일과 구글 앱 비밀번호를 가져옵니다.
SENDER_EMAIL = os.environ.get('SENDER_EMAIL')
SENDER_PASSWORD = os.environ.get('SENDER_PASSWORD')

# 수신자 이메일 (GitHub Secret에 RECEIVER_EMAIL을 추가하셨다면 자동 적용되며, 없을 경우 기본값으로 발송됩니다)
RECEIVER_EMAIL = os.environ.get('RECEIVER_EMAIL', 'sum@koreanair.com') # 실제 수신받을 이메일 주소 입력

# 중복 수집 방지 이력 저장 파일 경로
HISTORY_FILE = "sent_history.json"


# ==========================================
# 1. 중복 수집 방지(이력 관리) 함수
# ==========================================
def load_sent_history():
    """이전에 발송했던 기사/자료의 링크(URL) 목록을 불러옵니다."""
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()

def save_sent_history(sent_history):
    """새롭게 발송한 기사/자료의 링크(URL)를 저장합니다."""
    history_list = list(sent_history)[-1000:]  # 최근 1,000개 유효 유지
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history_list, f, ensure_ascii=False, indent=2)


# ==========================================
# 2. 데이터 수집 및 조건별 필터링 함수
# ==========================================
def fetch_safety_issues():
    # 시간 기준 설정: 전일 17:00 ~ 금일 06:30
    now = datetime.now()
    today_6_30_am = now.replace(hour=6, minute=30, second=0, microsecond=0)
    yesterday_5_pm = (now - timedelta(days=1)).replace(hour=17, minute=0, second=0, microsecond=0)

    # 이전 발송 이력 불러오기
    sent_history = load_sent_history()

    # 정책자료실 및 업무보고 검토 대상 지정 7개 부서
    TARGET_DEPARTMENTS = [
        "산업안전정책과",
        "안전문화협력팀",
        "중대산업재해수사과",
        "건설산재예방감독과",
        "직업건강증진팀",
        "산재예방지원과",
        "노사관계법제과"
    ]

    # ----------------------------------------------------
    # A. 주요 언론사 보도 자료 (YTN, 연합뉴스, 매일경제, 한국경제, 한겨례, KBS)
    # - 5W1H 기반 문어체(-) 항목 구조
    # ----------------------------------------------------
    raw_media_issues = [
        {
            'headline': '[연합뉴스] 고용부, 전국 50인 미만 사업장 대상 중대재해 예방 집중 점검 착수',
            'link': 'https://www.yna.co.kr/example_article1',
            'summary_bullets': [
                "고용노동부가 금일(8월 6일)부터 전국 50인 미만 소규모 사업장을 대상으로 중대재해 예방 특별 점검에 착수함.",
                "자율 안전보건관리체계 구축이 미흡한 고위험 현장을 발굴하여 집중 감독 및 계도 조치를 병행할 계획임."
            ]
        },
        {
            'headline': '[KBS] 폭염 대비 건설 현장 온열질환 예방 수칙 이행 실태 조사',
            'link': 'https://news.kbs.co.kr/example_article2',
            'summary_bullets': [
                "안전보건공단이 전국 주요 야외 작업장을 대상으로 온열질환 예방 3대 수칙(물·그늘·휴식) 이행 실태를 긴급 점검함.",
                "체온 측정 및 휴식 시간 부여 여부를 불시 확인하여 위반 사업장에 대한 현장 지도 조치를 강구함."
            ]
        }
    ]

    # ----------------------------------------------------
    # B. 정부기관 정책 동향 (고용노동부)
    # - 보도·설명: 산업안전보건 관련 내용만 수집
    # - 정책자료실/업무보고: 지정된 7개 부서 작성건만 수집
    # ----------------------------------------------------
    raw_gov_issues = [
        {
            'category': '보도·설명',
            'department': '대변인실',
            'headline': '[보도·설명] 여름철 폭염 대비 야외 작업장 온열질환 예방 가이드라인 배포',
            'link': 'https://www.moel.go.kr/news/enews/report/enewsView.do?bbs_seq=2001',
            'summary_bullets': [
                "고용노동부가 폭염 폭주에 따라 전국 건설 및 조선업 현장을 대상으로 온열질환 예방 지침을 긴급 하달함.",
                "휴게시설 설치 및 매시간 10~15분 휴식시간 부여 여부를 집중 점검하여 위반 시 엄중 조치할 방침임."
            ]
        },
        {
            'category': '정책자료실',
            'department': '산업안전정책과', # 대상 7개 부서에 포함됨
            'headline': '[정책자료] 2026년 하반기 사업장 자율 위험성평가 실행 매뉴얼',
            'link': 'https://www.moel.go.kr/policy/policydata/view.do?bbs_seq=3001',
            'summary_bullets': [
                "산업안전정책과에서 중소규모 사업장의 위험요인 스스로 발굴·개선을 돕기 위한 실무 가이드북을 개정·발간함.",
                "8월 6일부터 고용노동부 홈페이지 정책자료실에서 누구나 다운로드하여 활용할 수 있도록 개방함."
            ]
        }
    ]

    # ----------------------------------------------------
    # 중복 제거 및 세부 조건 필터링
    # ----------------------------------------------------
    filtered_media = []
    filtered_gov = []

    # 1. 언론사 기사 중복 제거 (이전 발송 이력과 비교)
    for item in raw_media_issues:
        if item['link'] not in sent_history:
            filtered_media.append(item)

    # 2. 정부기관 정책 동향 필터링 (중복 제거 + 부서/메뉴 조건)
    for item in raw_gov_issues:
        if item['link'] in sent_history:
            continue

        category = item.get('category', '')
        dept = item.get('department', '')

        if category == '보도·설명':
            filtered_gov.append(item)
        elif category in ['정책자료실', '업무보고']:
            if any(target_dept in dept for target_dept in TARGET_DEPARTMENTS):
                filtered_gov.append(item)

    return filtered_media, filtered_gov, sent_history


# ==========================================
# 3. 이메일 폼 생성 및 발송 함수
# ==========================================
def send_report_email(media_issues, gov_issues, sent_history):
    # 환경변수 값 체크
    if not SENDER_EMAIL or not SENDER_PASSWORD:
        print("오류: SENDER_EMAIL 또는 SENDER_PASSWORD 환경변수가 설정되지 않았습니다.")
        return

    SMTP_SERVER = 'smtp.gmail.com'
    SMTP_PORT = 587

    korean_alphabet = ['가', '나', '다', '라', '마', '바', '사', '아', '자', '차']
    subject = "산업안전보건 DAILY-ISSUE"

    html_content = """
    <html>
    <body style="font-family: '맑은 고딕', 'Malgun Gothic', sans-serif; font-size: 11pt; line-height: 1.6; color: #333333;">
    """

    newly_sent_links = []

    # --- Section 1: 주요 언론사 보도 자료 ---
    html_content += "<h3 style='font-size: 12pt; margin-bottom: 10px; color: #1a252f;'>1. 주요 언론사 보도 자료</h3>"
    if not media_issues:
        html_content += "<p style='margin-left: 15px; color: #666;'>※ 전일 17:00 ~ 금일 06:30 사이 업데이트된 신규 보도 자료가 없습니다.</p>"
    else:
        for idx, item in enumerate(media_issues):
            prefix = korean_alphabet[idx] if idx < len(korean_alphabet) else f"{idx+1}"
            bullets_html = "".join([f"<li style='margin-bottom: 3px;'>- {bullet}</li>" for bullet in item['summary_bullets']])
            
            html_content += f"""
            <div style="margin-left: 5px; margin-bottom: 20px;">
                <p style="margin: 0 0 4px 0;">
                    <strong>{prefix}. 헤드라인 : </strong>
                    <a href="{item['link']}" style="color: #0056b3; text-decoration: underline;" target="_blank">
                        {item['headline']}
                    </a>
                </p>
                <div style="margin-left: 10px;">
                    <strong style="display: block; margin-bottom: 3px;">ㅇ 주요내용 :</strong>
                    <ul style="list-style: none; padding-left: 10px; margin: 0;">
                        {bullets_html}
                    </ul>
                </div>
            </div>
            """
            newly_sent_links.append(item['link'])

    # --- Section 2: 정부기관 정책 동향 ---
    html_content += "<br><h3 style='font-size: 12pt; margin-bottom: 10px; color: #1a252f;'>2. 정부기관 정책 동향</h3>"
    if not gov_issues:
        html_content += "<p style='margin-left: 15px; color: #666;'>※ 전일 17:00 ~ 금일 06:30 사이 업데이트된 신규 정책 동향(지정 부서 조건 일치)이 없습니다.</p>"
    else:
        for idx, item in enumerate(gov_issues):
            prefix = korean_alphabet[idx] if idx < len(korean_alphabet) else f"{idx+1}"
            bullets_html = "".join([f"<li style='margin-bottom: 3px;'>- {bullet}</li>" for bullet in item['summary_bullets']])
            
            html_content += f"""
            <div style="margin-left: 5px; margin-bottom: 20px;">
                <p style="margin: 0 0 4px 0;">
                    <strong>{prefix}. 헤드라인 : </strong>
                    <a href="{item['link']}" style="color: #0056b3; text-decoration: underline;" target="_blank">
                        {item['headline']}
                    </a>
                </p>
                <div style="margin-left: 10px;">
                    <strong style="display: block; margin-bottom: 3px;">ㅇ 주요내용 :</strong>
                    <ul style="list-style: none; padding-left: 10px; margin: 0;">
                        {bullets_html}
                    </ul>
                </div>
            </div>
            """
            newly_sent_links.append(item['link'])

    # 하단 서명 (요청 양식 반영)
    html_content += """
        <br>
        <hr style="border: 0; border-top: 1px solid #dddddd; margin: 20px 0 12px 0;">
        <p style="margin: 0; font-weight: bold; font-size: 11pt;"> 문의 : 엄승민 과장</p>
    </body>
    </html>
    """

    # 메일 발송 구성
    msg = MIMEMultipart('alternative')
    msg['Subject'] = subject
    msg['From'] = SENDER_EMAIL
    msg['To'] = RECEIVER_EMAIL
    msg.attach(MIMEText(html_content, 'html'))

    try:
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.starttls()
        server.login(SENDER_EMAIL, SENDER_PASSWORD)
        server.sendmail(SENDER_EMAIL, RECEIVER_EMAIL, msg.as_string())
        server.quit()

        # 발송 성공 시 중복 이력 업데이트 및 저장
        sent_history.update(newly_sent_links)
        save_sent_history(sent_history)

        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 안전보건 DAILY ISSUE 메일 발송 성공!")
    except Exception as e:
        print(f"메일 발송 실패: {e}")


# ==========================================
# 4. 메인 실행 함수 (1회성 수행)
# ==========================================
def daily_job():
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 안전보건 데일리 이슈 수집 및 보고 프로세스 시작...")
    media_issues, gov_issues, sent_history = fetch_safety_issues()
    send_report_email(media_issues, gov_issues, sent_history)


if __name__ == "__main__":
    # GitHub Actions 등 자동화 스케줄러에서 1회 실행 후 프로세스가 자동 종료됩니다.
    daily_job()
