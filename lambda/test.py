import boto3

runtime = boto3.client("sagemaker-runtime")

def handler(event, context):
    endpoint_name = event["Endpoint"]["EndpointName"]
    test_data = "0.5,0.3,0.1,0.2,0.4,0.6,0.7"

    response = runtime.invoke_endpoint(
        EndpointName=endpoint_name,
        ContentType="text/csv",
        Body=test_data
    )

    prediction = response["Body"].read().decode()

    return {
        "endpoint": endpoint_name,
        "test_input": test_data,
        "prediction": prediction
    }