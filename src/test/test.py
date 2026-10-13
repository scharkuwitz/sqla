from workhub_agent.settings import get_settings
from workhub_agent.auth import decode_token, UserClaims

if __name__ == "__main__":
    secret = get_settings().jwt_secret.get_secret_value()
    token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoxMjY4MSwiY29tcGFueV9pZCI6MjAsInBlcm1pc3Npb24iOjIsImV4cCI6MTc5MTc5Nzc4Nn0.A4ma3x6YlVBAa6eS9WAQfpiAfu0HAENlbK550FCwNmQ"
    try:
        uclaim = decode_token(
            token,
            secret,
            require_exp=False,
        )
    except Exception as error:
        print(error)
