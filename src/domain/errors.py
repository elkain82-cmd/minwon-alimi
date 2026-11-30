class BusinessError(Exception):
    """재시도해도 결과가 같은 오류. 데이터나 설정을 고쳐야 해결된다."""


class InvalidPostError(BusinessError):
    pass


class InvalidRoutingRuleError(BusinessError):
    pass


class InvalidRoutingConfigError(BusinessError):
    pass


class ExternalSystemError(Exception):
    """외부 시스템(네트워크, 인증 만료 등) 오류.

    시간이 지나거나 자격 증명을 갱신하면 해결될 수 있다.
    내장 SystemError와 이름이 겹치지 않도록 ExternalSystemError로 둔다.
    """
