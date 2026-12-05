# 생성 앱 템플릿

- RSX 컴포넌트나 Dioxus 피처를 바꾸면 `minimal`과 `ssr`의 매크로 의존성을 확인하고, 저장소 루트에서 `python3 tests/smoke.py`로 새로 생성한 앱을 컴파일한다.
- HTML 문서 루트를 바꿀 때는 외부 `<html>` 태그를 응답에 직접 조립하고, Dioxus 0.7 RSX로 내부 컴포넌트를 렌더링한다.
- 템플릿 의존성이나 피처를 바꾸면 `cargo generate-lockfile --manifest-path templates/app/Cargo.toml`로 생성 앱용 잠금 파일을 갱신하고 `--locked`로 생성한 앱을 빌드한다.
