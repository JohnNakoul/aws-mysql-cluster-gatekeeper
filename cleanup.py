from botocore.exceptions import ClientError

def cleanup_instances_lb(ec2_client, instances_dict, lb_instance, sg_dict):
    print("\n--- Starting Cleanup ---")
    
    ids = []
    
    if isinstance(instances_dict, dict):
        for inst in instances_dict.values():
            ids.append(inst.id)
    elif isinstance(instances_dict, list):
        ids.extend([inst.id for inst in instances_dict])
        
    if lb_instance:
        ids.append(lb_instance.id)

    if ids:
        print(f"Terminating instances: {ids}")
        try:
            ec2_client.terminate_instances(InstanceIds=ids)
            waiter = ec2_client.get_waiter('instance_terminated')
            print("Waiting for instances to terminate")
            waiter.wait(InstanceIds=ids)
            print("All instances terminated.")
        except ClientError as e:
            print(f"Error terminating instances: {e}")
    else:
        print("No instances to terminate.")

    sg_ids = []
    if isinstance(sg_dict, dict):
        sg_ids = list(sg_dict.values())
    elif isinstance(sg_dict, list):
        sg_ids = sg_dict
        
    if sg_ids:
        print("Deleting security groups")
        for sg_id in set(sg_ids):
            try:
                ec2_client.delete_security_group(GroupId=sg_id)
                print(f"Deleted SG: {sg_id}")
            except ClientError as e:
                print(f"Failed to delete SG {sg_id}: {e}")