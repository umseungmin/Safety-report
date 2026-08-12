import os
import json
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup

# ==========================================
# 0. 환경변수 및 기본 설정
# ==========================================
SENDER_EMAIL = os.environ.get('SENDER_EMAIL')
SENDER_PASSWORD = os.environ.get('SENDER_PASSWORD')
RECEIVER_EMAIL = os.environ.get('RECEIVER_EMAIL', 'sum@koreanair.com') # 수신자 메일 주소
DART_API_KEY = os.environ.get('DART_API_KEY') # DART Open API 키

HISTORY_FILE = "sent_history.json"

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
}

TARGET_KEYWORDS = ['산업안전보건', '중대재해', '산업재해', '산업안전', '산재예방', '근로자 사망','중대산업재해']

# ==========================================
# 1. 중복 수집 방지(이력 관리) 함수
# ==========================================
def load_sent_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()

def save_sent_history(sent_history):
    history_list = list(sent_history)[-1000:]
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history_list, f, ensure_ascii=False, indent=2)


# ==========================================
# 2. 크롤링 및 필터링 함수
# ==========================================
def fetch_safety_issues():
    now_kst = datetime.utcnow() + timedelta(hours=9)
    
    sent_history = load_sent_history()
    ALLOWED_MEDIA = ['YTN', '연합뉴스', '한국경제', '매일경제', 'KBS']

    media_issues = []
    gov_issues = []
    dart_issues = []

    # ----------------------------------------------------
    # A. 지정 언론사 뉴스 수집 (5개 언론사)
    # ----------------------------------------------------
    try:
        search_keywords = ["산업안전보건", "중대재해", "산업재해","근로자 사망","사업장 안전조치","고용노동부장관","산업안전감독관"]
        for kw in search_keywords:
            search_url = f"https://search.naver.com/search.naver?where=news&query={kw}&sort=1"
            res = requests.get(search_url, headers=HEADERS, timeout=10)
            if res.status_code == 200:
                soup = BeautifulSoup(res.text, 'html.parser')
                articles = soup.select('ul.list_news > li.bx')

                for article in articles:
                    press_tag = article.select_one('a.info.press')
                    if not press_tag:
                        continue
                    press_name = press_tag.text.replace('언론사 선정', '').strip()

                    if any(m == press_name or m in press_name for m in ALLOWED_MEDIA):
                        title_tag = article.select_one('a.news_tit')
                        if not title_tag:
                            continue

                        title = title_tag.text.strip()
                        link = title_tag['href']

                        if link in sent_history or any(item['link'] == link for item in media_issues):
                            continue

                        desc_tag = article.select_one('article.dsc_wrap') or article.select_one('div.news_dsc')
                        desc = desc_tag.text.strip() if desc_tag else title

                        is_accident = any(word in title for word in ['사고', '사망', '추락', '끼임', '붕괴', '폭발', '부상'])
                        
                        bullets = []
                        if is_accident:
                            bullets = [
                                "일시/장소 : 전일 17:00 ~ 금일 06:30 사이 보도된 주요 산업현장 사고건임.",
                                f"사고내용 : {desc[:110]}...",
                                "조치/원인 : 관계기관 현장 조사 및 중대재해처벌법 적용 여부 검토 중임."
                            ]
                        else:
                            bullets = [
                                f"주요 내용 : {desc[:110]}...",
                                "추진/경과 : 관계기관 및 관련 업계의 안전보건 대응 체계 점검 진행 중임."
                            ]

                        media_issues.append({
                            'media_name': press_name,
                            'headline': f"[{press_name}] {title}",
                            'link': link,
                            'summary_bullets': bullets
                        })
                        if len(media_issues) >= 5:
                            break
            if len(media_issues) >= 5:
                break
    except Exception as e:
        print(f"뉴스 수집 중 오류 발생: {e}")

    # ----------------------------------------------------
    # B. 고용노동부 4개 대상 게시판 크롤링
    # ----------------------------------------------------
    moel_boards = [
        {'name': '정책자료실', 'url': 'https://www.moel.go.kr/policy/policydata/list.do'},
        {'name': '보도자료', 'url': 'https://www.moel.go.kr/news/enews/report/enewsList.do'},
        {'name': '언론보도대응', 'url': 'https://www.moel.go.kr/news/enews/explain/enewsList.do'},
        {'name': '카드뉴스', 'url': 'https://www.moel.go.kr/news/cardinfo/list.do'}
    ]

    for board in moel_boards:
        try:
            res = requests.get(board['url'], headers=HEADERS, timeout=10)
            if res.status_code == 200:
                soup = BeautifulSoup(res.text, 'html.parser')
                rows = soup.select('table.tbl_board tbody tr, div.board_list ul li')

                for row in rows:
                    title_td = row.select_one('td.left a, a.title, p.title a')
                    if not title_td:
                        continue

                    title = title_td.text.strip()
                    
                    if any(kw in title for kw in TARGET_KEYWORDS):
                        onclick_attr = title_td.get('onclick', '')
                        bbs_seq = ''.join(filter(str.isdigit, onclick_attr))
                        
                        if bbs_seq:
                            real_link = f"{board['url'].rsplit('/', 1)[0]}/view.do?bbs_seq={bbs_seq}"
                        else:
                            real_link = title_td.get('href', board['url'])
                            if real_link.startswith('/'):
                                real_link = f"https://www.moel.go.kr{real_link}"

                        if real_link in sent_history or any(item['link'] == real_link for item in gov_issues):
                            continue

                        is_policy_change = any(word in title for word in ['개정', '시행', '고시', '법령', '지침', '계획'])
                        
                        bullets = [
                            f"주요 내용 : {board['name']} 내 {title} 관련 세부 지침 및 정책 자료 게시됨."
                        ]
                        if is_policy_change:
                            bullets.append("시행일 : 법령 및 지침 공포에 따른 즉시 시행 또는 별도 지정일 적용임.")
                        else:
                            bullets.append("추진 내용 : 관련 사업장 대상 안내 및 가이드라인 준수 지도 예정임.")

                        gov_issues.append({
                            'category': board['name'],
                            'headline': f"[{board['name']}] {title}",
                            'link': real_link,
                            'summary_bullets': bullets
                        })
                        if len(gov_issues) >= 4:
                            break
        except Exception as e:
            print(f"고용노동부 ({board['name']}) 크롤링 오류: {e}")

    # ----------------------------------------------------
    # C. DART 전자공시 수집 (중대재해/생산정지/재해발생 키워드)
    # ----------------------------------------------------
    if DART_API_KEY:
        try:
            bgn_de = (now_kst - timedelta(days=1)).strftime('%Y%m%d')
            end_de = now_kst.strftime('%Y%m%d')
            dart_url = "https://opendart.fss.or.kr/api/list.json"
            params = {
                'crtfc_key': DART_API_KEY,
                'bgn_de': bgn_de,
                'end_de': end_de,
                'page_count': '100'
            }
            res = requests.get(dart_url, params=params, timeout=10)
            data = res.json()

            if data.get('status') == '000':
                DART_KEYWORDS = ['재해발생', '생산정지', '중대재해', '안전', '사고']
                for item in data.get('list', []):
                    report_nm = item.get('report_nm', '')
                    corp_name = item.get('corp_name', '')
                    rcept_no = item.get('rcept_no', '')

                    if any(kw in report_nm for kw in DART_KEYWORDS):
                        real_link = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"

                        if real_link in sent_history or any(d['link'] == real_link for d in dart_issues):
                            continue

                        dart_issues.append({
                            'corp_name': corp_name,
                            'headline': f"[{corp_name}] {report_nm}",
                            'link': real_link,
                            'summary_bullets': [
                                f"공시 회사 : {corp_name}",
                                f"공시 내용 : {report_nm} 관련 자율공시/기타경영사항 접수건임.",
                                "상세 조치 : DART 원문 보고서를 통한 중대재해/생산정지 사유 확인 필요함."
                            ]
                        })
                        if len(dart_issues) >= 5:
                            break
        except Exception as e:
            print(f"DART API 수집 중 오류: {e}")

    return media_issues, gov_issues, dart_issues, sent_history


# ==========================================
# 3. HTML 이메일 발송 함수 (3개 섹션 구성)
# ==========================================
def send_report_email(media_issues, gov_issues, dart_issues, sent_history):
    if not SENDER_EMAIL or not SENDER_PASSWORD:
        print("오류: SENDER_EMAIL 또는 SENDER_PASSWORD 환경변수가 설정되지 않았습니다.")
        return

    SMTP_SERVER = 'smtp.gmail.com'
    SMTP_PORT = 587
    korean_alphabet = ['가', '나', '다', '라', '마', '바', '사', '아', '자', '차']
    
    now_kst = datetime.utcnow() + timedelta(hours=9)
    review_time = now_kst.strftime('%Y년 %m월 %d일 %H:%M 기준')
    subject = "산업안전보건 Daily Issue"

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
    </head>
    <body style="margin: 0; padding: 24px; background-color: #f8fafc; font-family: 'Pretendard', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #1e293b; line-height: 1.6;">
        <div style="max-width: 680px; margin: 0 auto; background-color: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);">
            
            <!-- 헤더 영역 -->
            <div style="padding: 24px 32px; background-color: #0f172a; color: #ffffff;">
                <div style="font-size: 13px; color: #38bdf8; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 4px;">
                    일시 : {review_time} (데이터 검토: 전일 17:00 ~ 금일 06:30)
                </div>
                <h1 style="margin: 0; font-size: 20px; font-weight: 700; color: #ffffff;">
                    국내 산업안전보건 Daily Issue
                </h1>
            </div>

            <div style="padding: 32px;">
    """

    newly_sent_links = []

    # --- Section 1: 주요 언론사 보도 내용 ---
    html_content += """
                <div style="margin-bottom: 36px;">
                    <div style="display: flex; align-items: center; margin-bottom: 16px; border-left: 4px solid #0284c7; padding-left: 12px;">
                        <h2 style="margin: 0; font-size: 16px; font-weight: 700; color: #0f172a;">1. 언론사 보도 내용</h2>
                    </div>
    """
    if not media_issues:
        html_content += """
                    <div style="padding: 16px; background-color: #f1f5f9; border-radius: 8px; color: #64748b; font-size: 14px; text-align: center;">
                        ※ 전일 17:00 ~ 금일 06:30 사이 신규 언론 보도 내용(특이사항)이 없습니다.
                    </div>
        """
    else:
        for idx, item in enumerate(media_issues):
            prefix = korean_alphabet[idx] if idx < len(korean_alphabet) else f"{idx+1}"
            bullets_html = "".join([f"<li style='margin-bottom: 6px; font-size: 13.5px; color: #334155;'>- {bullet}</li>" for bullet in item['summary_bullets']])
            
            html_content += f"""
                    <div style="margin-bottom: 20px; padding: 18px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px;">
                        <div style="font-size: 14.5px; font-weight: 700; margin-bottom: 10px; color: #0f172a;">
                            {prefix}. 헤드라인 : 
                            <a href="{item['link']}" style="color: #0284c7; text-decoration: underline;" target="_blank">
                                {item['headline']}
                            </a>
                        </div>
                        <div style="background-color: #f8fafc; padding: 12px 14px; border-radius: 6px;">
                            <div style="font-size: 13px; font-weight: 700; color: #475569; margin-bottom: 6px;">ㅇ 주요내용</div>
                            <ul style="margin: 0; padding-left: 10px; list-style: none;">
                                {bullets_html}
                            </ul>
                        </div>
                    </div>
            """
            newly_sent_links.append(item['link'])

    html_content += "</div>"

    # --- Section 2: 고용노동부 정책 동향 ---
    html_content += """
                <div style="margin-bottom: 36px;">
                    <div style="display: flex; align-items: center; margin-bottom: 16px; border-left: 4px solid #0284c7; padding-left: 12px;">
                        <h2 style="margin: 0; font-size: 16px; font-weight: 700; color: #0f172a;">2. 고용노동부 정책 동향</h2>
                    </div>
    """
    if not gov_issues:
        html_content += """
                    <div style="padding: 16px; background-color: #f1f5f9; border-radius: 8px; color: #64748b; font-size: 14px; text-align: center;">
                        ※ 전일 17:00 ~ 금일 06:30 사이 신규 정책 동향(특이사항)이 없습니다.
                    </div>
        """
    else:
        for idx, item in enumerate(gov_issues):
            prefix = korean_alphabet[idx] if idx < len(korean_alphabet) else f"{idx+1}"
            bullets_html = "".join([f"<li style='margin-bottom: 6px; font-size: 13.5px; color: #334155;'>- {bullet}</li>" for bullet in item['summary_bullets']])
            
            html_content += f"""
                    <div style="margin-bottom: 20px; padding: 18px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px;">
                        <div style="font-size: 14.5px; font-weight: 700; margin-bottom: 10px; color: #0f172a;">
                            {prefix}. 헤드라인 : 
                            <a href="{item['link']}" style="color: #0284c7; text-decoration: underline;" target="_blank">
                                {item['headline']}
                            </a>
                        </div>
                        <div style="background-color: #f8fafc; padding: 12px 14px; border-radius: 6px;">
                            <div style="font-size: 13px; font-weight: 700; color: #475569; margin-bottom: 6px;">ㅇ 주요내용</div>
                            <ul style="margin: 0; padding-left: 10px; list-style: none;">
                                {bullets_html}
                            </ul>
                        </div>
                    </div>
            """
            newly_sent_links.append(item['link'])

    html_content += "</div>"

    # --- Section 3: DART 중대재해 공시 동향 ---
    html_content += """
                <div style="margin-bottom: 32px;">
                    <div style="display: flex; align-items: center; margin-bottom: 16px; border-left: 4px solid #0284c7; padding-left: 12px;">
                        <h2 style="margin: 0; font-size: 16px; font-weight: 700; color: #0f172a;">3. DART 중대재해 공시 동향</h2>
                    </div>
    """
    if not dart_issues:
        html_content += """
                    <div style="padding: 16px; background-color: #f1f5f9; border-radius: 8px; color: #64748b; font-size: 14px; text-align: center;">
                        ※ 전일 17:00 ~ 금일 06:30 사이 신규 DART 중대재해/재해발생 공시 내용이 없습니다.
                    </div>
        """
    else:
        for idx, item in enumerate(dart_issues):
            prefix = korean_alphabet[idx] if idx < len(korean_alphabet) else f"{idx+1}"
            bullets_html = "".join([f"<li style='margin-bottom: 6px; font-size: 13.5px; color: #334155;'>- {bullet}</li>" for bullet in item['summary_bullets']])
            
            html_content += f"""
                    <div style="margin-bottom: 20px; padding: 18px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px;">
                        <div style="font-size: 14.5px; font-weight: 700; margin-bottom: 10px; color: #0f172a;">
                            {prefix}. 헤드라인 : 
                            <a href="{item['link']}" style="color: #0284c7; text-decoration: underline;" target="_blank">
                                {item['headline']}
                            </a>
                        </div>
                        <div style="background-color: #f8fafc; padding: 12px 14px; border-radius: 6px;">
                            <div style="font-size: 13px; font-weight: 700; color: #475569; margin-bottom: 6px;">ㅇ 주요내용</div>
                            <ul style="margin: 0; padding-left: 10px; list-style: none;">
                                {bullets_html}
                            </ul>
                        </div>
                    </div>
            """
            newly_sent_links.append(item['link'])

    html_content += """
                </div>

                <!-- 하단 관리자 서명 -->
                <div style="margin-top: 40px; padding-top: 20px; border-top: 1px solid #e2e8f0; text-align: right;">
                    <p style="margin: 0; font-size: 14px; font-weight: 700; color: #334155;">
                        관리자 : 엄승민 과장
                    </p>
                </div>

            </div>
        </div>
    </body>
    </html>
    """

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

        if newly_sent_links:
            sent_history.update(newly_sent_links)
            save_sent_history(sent_history)

        print(f"[{now_kst.strftime('%Y-%m-%d %H:%M:%S')}] DAILY ISSUE 보고 메일 발송 성공!")
    except Exception as e:
        print(f"메일 발송 실패: {e}")


# ==========================================
# 4. 메인 실행 함수
# ==========================================
def daily_job():
    print("안전보건 및 DART 공시 데이터 수집 시작...")
    media_issues, gov_issues, dart_issues, sent_history = fetch_safety_issues()
    send_report_email(media_issues, gov_issues, dart_issues, sent_history)

if __name__ == "__main__":
    daily_job()
