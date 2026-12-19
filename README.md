# Subtitle Studio · 배경음에 묻힌 대사와 깨지는 자막 시간표를 어떻게 지켰을까?

**개인 프로젝트 (2026.05 ~ 2026.09)** · 음성 분리 / 강제 시간 정렬 / 타임라인 보존 번역 파이프라인

긴 영상의 자막을 로컬에서 자동 생성할 때 세 가지 문제가 연달아 생겼다. 발화가 끝난 뒤에야 자막이 뜨는 밀림 현상, 배경음에 묻힌 짧은 대사 누락, 그리고 LLM에 SRT를 통째로 번역시키면 타임코드와 줄 번호가 망가지는 문제였다.

모델만 바꾸지 않고 **누락 구간의 원본과 Demucs 분리 음원을 직접 번갈아 청취**하며 입력 음성과 단계 경계를 분리했다.

![Subtitle Studio 시작 화면](assets/subtitle_studio_start.png)

[타임라인 코어 코드](src/subtitle_timeline.py) · [단위 테스트](tests/test_subtitle_timeline.py) · [아키텍처 노트](docs/architecture.md) · [트러블슈팅 기록](docs/troubleshooting.md) · [다른 프로젝트](https://github.com/wonhyo-11)

---

## 시행착오와 구조 변경

| 문제 | 원인 | 적용한 해결 |
|---|---|---|
| 자막이 발화보다 늦게 뜸 | Whisper 단일 추론 타임스탬프 밀림 | 전사와 정렬을 분리해 **WhisperX 강제 정렬** 적용 (별도 venv 격리) |
| 배경음 구간 대사 누락 | 낮은 신호 대 잡음비(SNR) | 누락 구간 청취 비교 후 **Demucs 음성 분리**를 전처리 단계에 편입 |
| 음성 분리 처리 시간 급증 | 30초 짧은 청크마다 Demucs 반복 호출 | **10분 대블록으로 먼저 분리**한 뒤 짧은 ASR 청크로 재분할 |
| 번역 후 타임코드·번호 훼손 | SRT 원문을 그대로 LLM에 전달 | 시간표(`timing`)는 로컬 고정, **200줄 단위 `[id]대사[/id]`**만 번역 후 검증 재조립 |

---

## 직접 확인하기 (타임라인 분리 · 검증 · 재조립 코어)

원본 로컬 GUI 앱은 대용량 GPU 체크포인트와 개인 로컬 가상환경에 종속되어 있어, 본 저장소에는 **외부 패키지 없이 실행 가능한 타임라인 보존 번역 코어(`src/subtitle_timeline.py`)**와 설계·트러블슈팅 기록을 공개한다.

```bash
python -m unittest discover -s tests -v
python -m src.subtitle_timeline --demo
```

- `SPLIT_TRANSLATION_COUNT = 200` 기준 분할 및 마지막 잔여 블록(1~2줄) 처리
- 누락·중복·미등록 ID와 빈 번역 줄 자동 검출 (`ValidationReport`)
- 번역 결과에 시간 문자열이 섞여도 원본 시간 정보로 SRT 재조립

## 순서가 섞이면 복원하고, 번호가 중복되면 중단한다

아래 예시는 프로젝트 폴더에서 Python 3.10 이상으로 실행할 수 있다. 원래 타임라인은 로컬에 두고 번역문만 번호로 연결한다.

~~~python
from src.subtitle_timeline import TimingRecord, checked_srt

times = [TimingRecord(1, 1.25, 3.8), TimingRecord(2, 4.0, 5.5)]
print(checked_srt(times, ["[2]네, 잘 들려요.[/2]\n[1]들리시나요?[/1]"]))
~~~

~~~srt
1
00:00:01,250 --> 00:00:03,800
들리시나요?

2
00:00:04,000 --> 00:00:05,500
네, 잘 들려요.
~~~

번호가 중복되거나 닫는 태그가 틀리면 `checked_srt`는 파일을 만들기 전에 오류를 반환한다. 숫자 태그는 구분자로 예약했다. 번역 블록 밖의 설명과 대사 안의 빈 줄은 거부하고, 일반 줄바꿈은 보존한다. [예외 처리 테스트](tests/test_integrity.py)

## 검증 범위와 한계

- 공개 모듈은 **번호·타임라인 구조 무결성**을 보장하며, 번역의 의미 정확도나 앞선 ASR·WhisperX 정렬 오차 자체는 교정하지 않는다.
- Gemini 번역 단계는 수동 복사·붙여넣기 흐름을 전제로 설계했고, GPU 전사 품질은 대규모 정답 코퍼스 기반 WER 측정 대신 누락 구간 수동 청취 비교 중심으로 점검했다.
